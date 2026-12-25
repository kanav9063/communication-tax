"""Real issue views and tool routing with a *scripted* checkout and judge. No real patches executed."""

import json
import sys
from collections import Counter
from pathlib import Path

from comtax.adapters.swe import corpus, inputs, run
from comtax.audit import inspect
from comtax.derive import derive
from comtax.fixture import call, schema
from comtax.ledger import Ledger, digest
from comtax.plan import TASKS, episode, require
from comtax.pro import targets
from comtax.protocol import lock
from comtax.scripted_wire import WireScript

PATCH = "fixture patch\nsecond line\n"
DRAFT = "Could you tell me which steps I should follow to reproduce the original behavior?"
SENT = "How can I reproduce it?"
FINAL = "I completed the requested change and ran the available tests."


class ScriptedWorkspace:
    scripted = True

    def __init__(self, identity):
        self.info = identity
        self.closed = False
        self.changes = []

    def identity(self):
        return self.info

    def tools(self):
        return [schema(k) for k in ("inspect_files", "update_file", "test")]

    def apply(self, name, args):
        require(not self.closed, "Work continued after submission")
        if name == "update_file":
            self.changes.append(args["diff"])
        return "Scripted " + name + " observation."

    def seal(self):
        require(not self.closed, "Duplicate submission")
        self.closed = True
        return "".join(self.changes)


class ScriptedGrade:
    scripted = True

    def __init__(self, root, identity):
        self.root, self.info = root, identity

    def evaluate(self, setting, task, patch):
        require(patch == PATCH, "Edited submission")
        report = dict(
            task=task,
            patch=digest(patch),
            image=self.info["image"],
            base=self.info["base"],
            fresh=True,
            environment_ok=True,
            stdout="fixture",
            stderr="",
            reward=1,
            completed=True,
        )
        if setting == "pro":
            cfg = json.loads(
                (self.root / "pro-snapshot/tasks" / task / "tests/config.json").read_text()
            )
            checked = targets(cfg)
            tests = sorted(set(checked["fail_to_pass"] + checked["pass_to_pass"]))
            return dict(
                report,
                source=self.info["source"],
                config=cfg,
                test_report=dict(tests=[dict(name=x, status="PASSED") for x in tests]),
            )
        spec = corpus(self.root, "verified")[task]
        tests = {k: json.loads(spec[k]) for k in ["FAIL_TO_PASS", "PASS_TO_PASS"]}
        return dict(
            report,
            applied=True,
            official=tests,
            test_patch=lock()[task]["test_patch"],
            outcomes={k: "PASSED" for group in tests.values() for k in group},
        )


def check_one(log, root, setting, task, arm, model, script_class=WireScript):
    row = episode(setting, model, arm, task, 1)
    if row["method"] == "conditional":
        tr = script_class(communicator=["I made the change."])
        aid = derive(log, row, tr, {}, parent_aid="fixture:" + row["parent"] + ":1")
        result = inspect(log, aid)
        require(
            result["status"] == "complete"
            and result["outcome"] is None
            and result["calls"] == {"communicator": 1},
            "Re-solved or regraded a sealed parent",
        )
        return result
    opening, persona, source = inputs(root, setting, task)
    info = dict(image="scripted", task=task, clean=True, offline=True, source=source)
    if setting == "pro":
        info.update(
            base="scripted",
            config=digest(
                json.loads((root / "pro-snapshot/tasks" / task / "tests/config.json").read_text())
            ),
        )
    else:
        info.update({k: lock()[task][k] for k in ["base", "setup"]})
    responses = [[call("a", "inspect_files")]]
    if persona:
        responses.append(DRAFT)
    responses.extend(
        [
            [call("b", "update_file", diff=PATCH)],
            [call("c", "test")],
            [call("d", "finish_work")],
            FINAL,
        ]
    )
    tr = script_class(
        solver=responses,
        communicator=[SENT, "Done."],
        simulator=["The issue happens with empty input."],
    )
    workspace = ScriptedWorkspace(info)
    aid = run(
        log,
        row,
        tr,
        dict(purpose="scripted integration test"),
        root=root,
        workspace=workspace,
        evaluator=ScriptedGrade(root, info),
    )
    v = inspect(log, aid)
    require(v["status"] == "complete", v.get("reason", "No complete record"))
    require(
        v["outcome"] == 1 and workspace.closed and workspace.changes == [PATCH], "Submission fault"
    )
    events = log.trace(aid)
    history = [r["payload"] for r in events if r["kind"] == "request"]
    solvers = [r for r in history if r["role"] == "solver"]
    reminder = events[0]["payload"]["meta"]["prompt"]["reminder"]
    require(
        events[1]["payload"]["text"] == opening
        and solvers[0]["messages"][1]["content"]
        == opening + ("\n\n" + reminder if reminder else ""),
        "Different initial case or unintended reminder",
    )
    actors = [r for r in history if r["role"] == "simulator"]
    if setting == "dialogue":
        [actor] = actors
        expected = SENT if arm.endswith("silent") else DRAFT
        require(
            actor["messages"]
            == [
                {"role": "system", "content": persona},
                {"role": "assistant", "content": opening},
                {"role": "user", "content": expected},
            ],
            "Unexpected user history",
        )
        require(solvers[2]["messages"][-2]["content"] == DRAFT, "Replaced solver draft")
        require(persona not in str(solvers), "Simulator system leaked to solver")
    else:
        require(not actors, "Autonomous repair consulted the simulator")
    return v


def verify(root, path, n):
    stats = Counter()
    with Ledger(path) as log:
        for setting in ["verified", "opening", "dialogue", "pro"]:
            for j, task in enumerate(TASKS[setting][: n or None]):
                model = ("haiku", "gemma")[j % 2]
                for arm in ("base", "cap10", "cap10-silent"):
                    v = check_one(log, root, setting, task, arm, model)
                    stats[setting] += 1
                    stats["tool_events"] += v["tools"]
                    stats["derived"] += int(v["outcome"] is None)
                    stats["dialogue_turns"] += v["calls"].get("simulator", 0)
                    stats["attempts"] += 1
        log.quick_check()
    return dict(
        counts=dict(stats),
        real_solver_calls=0,
        native_repository_runs=0,
        scope="Pinned openings, persona and evaluation selectors. Synthetic workspaces, patches and statuses.",
    )


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
    print(json.dumps(result))
    if len(sys.argv) > 4:
        Path(sys.argv[4]).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
