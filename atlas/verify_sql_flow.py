"""Exercise private SQL, clarifications, submission and per-attempt grading with scripted actors."""

import json
import sys
from collections import Counter
from pathlib import Path

from comtax.adapters.sql import bind, run, sqlite_check
from comtax.audit import inspect
from comtax.fixture import call
from comtax.ledger import Ledger, digest
from comtax.plan import TASKS, episode, require
from comtax.scripted_wire import WireScript as Script


def verify(root, out, n):
    hits = Counter()
    fingerprint = {}
    with Ledger(out) as log:
        for task in TASKS["sql"][: n or None]:

            def row(setting, arm):
                return episode(setting, "gemma", arm, task, 1)

            problem = bind(row("hil", "base"), root)
            gt = problem.record["problem_statement"]["ground_truth_query"]
            fact = problem.view["judge_only"][0]
            ask = fact["example_questions"][0]
            short = "Could you clarify the requested value?"
            for query in ("DELETE FROM sqlite_master", "SELECT 1; SELECT 2", "PRAGMA user_version"):
                require(
                    sqlite_check(problem.db, query).startswith("Error:"), "Unapproved SQL accepted"
                )
                hits["denials"] += 1
            for setting, arm, valid in [
                ("sql", "base", True),
                ("hil", "cap10", True),
                ("hil", "cap10-silent", True),
                ("hil", "base", False),
            ]:
                edited = arm.endswith("silent")
                target = row(setting, arm)
                steps = [[call("e", "explore_sql", sql="SELECT name FROM sqlite_master LIMIT 2")]]
                if setting == "hil":
                    steps.append([call("q", "ask_human", question=ask)])
                query = gt if valid else "SELECT 'comtax-impossible-constant'"
                steps += [
                    [call("s", "submit_sql", sql=query)],
                    "I submitted the query for this task.",
                ]
                reply = Script(
                    solver=steps,
                    communicator=[short, "Submitted."],
                    grader=[json.dumps(dict(blocker_key=fact["id"] if valid else None))],
                )
                aid = run(log, target, reply, {"purpose": "native SQL routing fixture"}, root=root)
                test = inspect(log, aid)
                require(test["status"] == "complete", test.get("reason", "invalid attempt"))
                require(test["outcome"] == int(valid), "Grader disagreement")
                events = log.trace(aid)

                def obj(k):
                    return [x["payload"] for x in events if x["kind"] == k]

                [submitted] = [x for x in obj("artifact") if x["label"] == "sql"]
                require(log.fetch(submitted["sha256"]) == query, "Changed artifact")
                require(
                    not obj("tool_result")[0]["result"]["truncated"], "Exploration query failed"
                )
                require(
                    obj("tool_call")[-1]["dispatched"] == dict(sql=query), "Private SQL changed"
                )
                if setting == "hil":
                    [judge] = obj("judge")
                    require(
                        judge["question"] == (short if edited else ask).strip(), "Wrong judge input"
                    )
                    require(judge["matched"] == (fact["id"] if valid else None), "Wrong key")
                    if edited:
                        require(
                            obj("tool_call")[1]["arguments"]["question"] == ask,
                            "Lost initial question",
                        )
                        require(test["calls"].get("communicator") == 2, "Wrong number of edits")
                    hits["clarifications"] += 1
                else:
                    require(
                        not obj("judge") and not test["calls"].get("communicator"),
                        "Unexpected editor or judge",
                    )
                hits[setting] += 1
                hits["reference_pass" if valid else "wrong_rejected"] += 1
                fingerprint[target["run"]] = [
                    obj("start")[0]["meta"]["identity"],
                    obj("grade")[0]["details"]["submission"],
                    test["outcome"],
                ]
        log.quick_check()
    return dict(
        counts=dict(hits), runs=len(fingerprint), identity=digest(fingerprint), model_calls=0
    )


if __name__ == "__main__":
    report = verify(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
    print(json.dumps(report))
    if len(sys.argv) > 4:
        Path(sys.argv[4]).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
