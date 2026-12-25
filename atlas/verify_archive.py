"""Reconstruct *delivered* text and regrade Gemma with the archived Sonnet user.
One condition per process. Aggregates in the release, row data in private storage.
"""

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from loguru import logger
from tau2.data_model.semantic_communication import CommunicateScoring
from tau2.data_model.simulation import SimulationRun
from tau2.domains.telecom import environment as telecom
from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
from tau2.orchestrator.orchestrator import DEFAULT_FIRST_AGENT_MESSAGE

from comtax.ledger import digest, wire
from comtax.plan import TASKS, require


def replay(folder, out, limit=0):
    logger.remove()
    condition = folder.name.split("_")[1]
    ids = json.loads(Path("../experiments/telecom/tasks.json").read_text())
    aliases = {ids[k]: k for k in TASKS["published"]}
    reference = {t.id: t for t in telecom.get_tasks(None)}
    released = {
        (r["task"], int(r["trial"])): r
        for r in csv.DictReader(open("../data/telecom/notices.csv"))
        if r["customer"] == "sonnet" and r["condition"] == condition
    }
    totals = Counter()
    gaps = []
    rows = []
    chat = defaultdict(list)
    for line in (folder / "chat_view.jsonl").open():
        v = json.loads(line)
        chat[v["task_id"], v["seed"]].append(v)
    sims = json.loads((folder / "results.json").read_text())["simulations"]
    require(
        len(sims) == len(released) == 616
        and {(aliases[s["task_id"]], s["trial"]) for s in sims} == set(released),
        "Archive mismatch",
    )
    for recorded in sorted(sims, key=lambda v: (aliases[v["task_id"]], v["trial"]))[
        : limit or None
    ]:
        sim = SimulationRun.model_validate(recorded)
        alias = aliases[sim.task_id]
        official = released[alias, sim.trial]
        grade = sim.reward_info.reward
        sim.reward_info = None
        task = reference[sim.task_id]
        require(
            [x.value for x in task.evaluation_criteria.reward_basis] == ["ENV_ASSERTION"],
            "Wrong rubric",
        )
        calc = evaluate_simulation(
            sim,
            task,
            EvaluationType.ALL,
            False,
            "telecom",
            strict_replay=True,
            communicate_scoring=CommunicateScoring(scorer="substring"),
        )
        obs = chat[sim.task_id, sim.seed]
        last = max([u["attempt"] for u in obs], default=-1)
        cache = defaultdict(set)
        for u in obs:
            if u["attempt"] == last:
                cache[u["agent_text"]].add(u["customer_sees"])
        raw = recorded["messages"]
        drafts = [
            m["content"]
            for m in raw[:-1]
            if m["role"] == "assistant" and m.get("content") and not m.get("tool_calls")
        ]
        require(drafts and drafts[0] == DEFAULT_FIRST_AGENT_MESSAGE.content, "Missing greeting")
        bad = [s for s in drafts if len(cache[s]) != 1]
        metrics = Counter()
        tools = Counter()
        for m in raw:
            if m["role"] != "assistant":
                continue
            for a in m.get("tool_calls") or []:
                tools[a["name"]] += 1
            if not m.get("raw_data"):
                continue
            msg = m["raw_data"]["choices"][0]["message"]
            metrics["assistant_payloads"] += 1
            metrics["mixed_payloads"] += int(
                bool(msg.get("content")) and bool(msg.get("tool_calls"))
            )
            metrics["with_reasoning"] += int(
                bool(
                    msg.get("reasoning_content")
                    or (msg.get("provider_specific_fields") or {}).get("reasoning_content")
                )
            )
        metrics["handed_off"] = int(any(k.startswith("transfer_to_human") for k in tools))
        metrics["n"] = 1
        metrics["success"] = int(calc.reward)
        metrics["replayed"] = int(calc.reward == grade == int(official["passed"]))
        metrics["unmapped"] = sum(len(cache[x]) == 0 for x in bad)
        metrics["ambiguous"] = len(bad) - metrics["unmapped"]
        metrics["raw_views"] = len(obs)
        metrics["fixed_openers"] = 1
        metrics["terminal_assistant"] = int(raw[-1]["role"] == "assistant")
        metrics["drafts_match"] = int(
            len(drafts) == int(official["replies"])
            and sum(len(s.split()) for s in drafts) == int(official["draft_words"])
        )
        lengths = None
        if not bad:
            delivered = [next(iter(cache[s])) for s in drafts]
            lengths = [len(s.split()) for s in delivered[1:]]
            metrics["changed_openers"] = int(delivered[0] != drafts[0])
            metrics["sent_match"] = int(
                sum(len(s.split()) for s in delivered) == int(official["sent_words"])
            )
            metrics["eligible"] = int(len(lengths) > 0)
            metrics["messages"] = len(lengths)
            metrics["draft_words"] = sum(len(s.split()) for s in drafts[1:])
            metrics["words"] = sum(lengths)
            metrics["over_ten"] = sum(n > 10 for n in lengths)
            metrics["empty"] = lengths.count(0)
            metrics["within"] = int(bool(lengths) and all(0 < n <= 10 for n in lengths))
            metrics["both"] = metrics["success"] * metrics["within"]
        if (
            any(metrics[x] != 1 for x in ("drafts_match", "sent_match", "replayed"))
            or bad
            or metrics["handed_off"] != int(official["handoff"])
        ):
            gaps.append([alias, sim.trial])
        rows.append(
            [
                alias,
                sim.trial,
                metrics["success"],
                metrics["handed_off"],
                lengths,
                dict(tools),
                metrics["with_reasoning"],
                metrics["assistant_payloads"],
                digest(recorded),
            ]
        )
        totals.update(metrics)
    totals["n_anomalies"] = len(gaps)
    summary = {"condition": condition, "totals": dict(totals), "rows_digest": digest(rows)}
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    (out / f"{condition}.private.json.gz").write_bytes(
        gzip.compress(wire({"rows": rows, "gaps": gaps}), mtime=0)
    )
    (out / f"{condition}.json").write_bytes(wire(summary))
    print(condition, dict(totals))
    require(not gaps, "Unexplained differences")
    return summary


if __name__ == "__main__":
    replay(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 0)
