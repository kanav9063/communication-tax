"""One registered task through every solver × prompt × adapter route, offline.

Fixtures carry test markers for provider fields. Run the four groups under their
own dependencies, then read them together with --collect. No provider client.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax import optional_style
from comtax.analysis import attach_metrics
from comtax.audit import inspect
from comtax.derive import derive
from comtax.fixture import call, row_for
from comtax.ledger import Ledger, digest, wire
from comtax.plan import MODELS, cells, prompt, require
from comtax.routing import plan_hash
from comtax.scoring import attach
from comtax.scripted_wire import Offline, WireScript
from comtax.vertex import endpoint

GROUPS = {
    "telecom": ("published", "revised", "bank"),
    "vehicle": ("car",),
    "data": ("sql", "hil"),
    "issues": ("pro", "verified", "opening", "dialogue"),
}
MARKER = "QA-THOUGHT-RETENTION-"
OPAQUE = "QA-SERVICE-ONLY-"
NAMES = {m["endpoint"]: name for name, m in MODELS.items()}


class Shaped(Offline):
    """Synthetic strings only. They test storage, never model behavior."""

    index = 0

    def post(self, model, body):
        self.index += 1
        obj = super().post(model, body)
        marker = MARKER + str(self.index)
        sensitive = OPAQUE + str(self.index)
        if self.role == "solver":
            if NAMES[model] == "gemma":
                obj["choices"][0]["message"]["reasoning_content"] = marker
                obj["usage"]["completion_tokens_details"] = {"reasoning_tokens": 1}
            elif endpoint(model)[0] == "claude":
                obj["content"].insert(
                    0, dict(type="thinking", thinking=marker, signature=sensitive)
                )
            elif endpoint(model)[0] == "gemini":
                obj["candidates"][0]["content"]["parts"].insert(
                    0, dict(text=marker, thought=True, thoughtSignature=sensitive)
                )
                obj["usageMetadata"].update(thoughtsTokenCount=1, totalTokenCount=20)
        return obj


class TestScript(WireScript):
    def __init__(self, **roles):
        super().__init__(**roles)
        self.connection = Shaped(roles)


def sql_case(log, root, row):
    from comtax.adapters.sql import bind, run

    if row["method"] == "conditional":
        derive(
            log,
            row,
            TestScript(communicator=["Sent."]),
            {},
            parent_aid="fixture:" + row["parent"] + ":1",
        )
        return
    problem = bind(row, root)
    gold = problem.record["problem_statement"]["ground_truth_query"]
    steps = [[call("x", "explore_sql", sql="SELECT name FROM sqlite_master LIMIT 2")]]
    judges = []
    if row["setting"] == "hil":
        fact = problem.view["judge_only"][0]
        steps.append([call("q", "ask_human", question=fact["example_questions"][0])])
        judges.append(json.dumps(dict(blocker_key=fact["id"])))
    steps.extend([[call("s", "submit_sql", sql=gold)], "I have submitted the query."])
    script = TestScript(solver=steps, communicator=["Which value?", "Sent."], grader=judges)
    aid = run(log, row, script, {"source": "scripted matrix"}, root=root)
    require(inspect(log, aid).get("outcome") == 1, "Reference SQL answer failed")


def run_one(log, row, root, mock):
    s, m, a, t = (row[k] for k in ("setting", "model", "arm", "task"))
    if s in GROUPS["telecom"]:
        from verify_tau_flow import logger, one

        logger.remove()
        one(log, s, a, m, script_class=TestScript)
    elif s == "car":
        from verify_car_flow import challenge, load

        task = next(task for task in load(root, row["split"]) if task.task_id == t)
        _, _, terminal, _ = challenge(task, log, root, mock, a, model=m, script_class=TestScript)
        require(not terminal, "Select an issue with an outgoing message")
    elif s in GROUPS["data"]:
        sql_case(log, root, row)
    else:
        from verify_repo_flow import check_one

        check_one(log, root, s, t, a, m, script_class=TestScript)
    aid = "fixture:" + row["run"] + ":1"
    attach_metrics(log, aid)
    attach(log, aid)
    return aid


def readback(log, aid, counts, check_digest=True):
    rep = inspect(log, aid)
    require(rep["status"] == "complete", rep.get("reason", "Unsealed fixture"))
    tx = log.trace(aid)
    meta = tx[0]["payload"]["meta"]
    row = meta["assignment"]
    require(row == row_for(row["cell"]), "Unexpected route")
    require(
        not check_digest or digest(meta["prompt"]) == row["prompt_hash"],
        "Exact instruction unavailable",
    )
    require(len(log.scores(aid)) == 10, "Missing later grades")
    edit = bool(meta["prompt"]["editor_prompt"])
    require(bool(rep["calls"].get("communicator")) == edit, "No editor on intended route")
    counts["cells"] += 1
    counts["edited_cells"] += int(edit)
    counts["scores"] += len(log.scores(aid))
    counts["conditional"] += int(row["method"] == "conditional")
    require(OPAQUE.encode() not in wire(tx), "Service-only field persisted")
    call_index = 0
    for event in tx:
        p = event["payload"]
        if event["kind"] == "response":
            call_index += 1
            counts[p["role"] + "_calls"] += 1
            if p["role"] == "solver":
                model = NAMES[p["model"]]
                state = p["reasoning"]
                expected = {
                    "scout": "unsupported",
                    "maverick": "unsupported",
                    "gemma": "returned",
                }.get(model, "summary")
                require(state["status"] == expected, "Reasoning status drift")
                counts["solver_" + expected] += 1
                if expected != "unsupported":
                    marker = MARKER + str(call_index)
                    require(
                        state["blocks"] == [marker] and marker.encode() in wire(p["raw"]),
                        "Lost provider field",
                    )
                require(
                    MARKER not in p["text"] and MARKER.encode() not in wire(p["tools"]),
                    "Private field became public",
                )
        elif event["kind"] == "request":
            require(MARKER.encode() not in wire(p["messages"]), "Private field entered chat")
            if p["role"] != "solver":
                require(MARKER.encode() not in wire(p), "Private field crossed actors")
        else:
            require(
                MARKER.encode() not in wire(p), "Unexpected private field outside provider exchange"
            )
    return row["cell"]


def verify(folder, groups, *, strict=True, smoke=False):
    counts = Counter()
    seen = []
    for group in groups:
        with Ledger(folder / (group + ".sqlite"), read_only=True) as log:
            log.quick_check()
            for aid, lane, run, n in log.attempts():
                require(lane == "fixture" and n == 1, "Do not mix studies or retries")
                seen.append(readback(log, aid, counts, strict))
    expected = [c["cell"] for c in cells() if any(c["setting"] in GROUPS[g] for g in groups)]
    if smoke:
        expected = expected[:1]
    require(sorted(seen) == sorted(expected), "Missing or duplicate cells")
    return dict(
        plan=plan_hash(),
        counts=dict(counts),
        cell_hash=digest(sorted(seen)),
        exact_prompts=strict,
        external_calls=0,
        scope="One task per setting, every registered model and instruction format. Scripted actors and synthetic reasoning markers. Native Telecom, Banking, CAR and SQL adapters. Real issue views with a scripted checkout and evaluator. No live endpoints or official repository tests.",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--group", choices=list(GROUPS))
    mode.add_argument("--collect", action="store_true")
    cli.add_argument("--root", type=Path, default=Path("/inputs"))
    cli.add_argument("--mock", type=Path, default=Path("/car/mock_data"))
    cli.add_argument("--smoke", action="store_true")
    cli.add_argument("--allow-placeholder", action="store_true")
    a = cli.parse_args()
    strict = not a.allow_placeholder
    require(not a.collect or not a.smoke, "Cannot collect a partial sample")
    if a.group:
        a.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = a.directory / (a.group + ".sqlite")
        require(not path.exists(), "Choose a fresh output")
        with Ledger(path) as journal:
            for c in cells():
                if c["setting"] not in GROUPS[a.group]:
                    continue
                row = row_for(c["cell"])
                if strict:
                    require(
                        not optional_style.placeholder(prompt(c["arm"], c["setting"])),
                        "Set the local style file",
                    )
                aid = run_one(journal, row, a.root, a.mock)
                readback(journal, aid, Counter(), strict)
                if a.smoke:
                    break
    result = verify(
        a.directory, [a.group] if a.group else list(GROUPS), strict=strict, smoke=a.smoke
    )
    if a.collect:
        with (a.directory / "totals.json").open("x") as f:
            f.write(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(result["counts"])
