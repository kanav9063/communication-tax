"""Check that saved benchmark evidence actually supports the recorded decision.
No calls or mutating evaluator operations. An adapter can supply additional native replay.
"""

import json
from functools import lru_cache

from .identity import expected
from .ledger import digest
from .plan import ROOT, require
from .release import adapter
from .routing import as_text


@lru_cache(maxsize=1)
def telecom_names():
    return json.loads((ROOT.parent / "experiments/telecom/tasks.json").read_bytes())


def one(values):
    require(len(values) == 1, "Expected exactly one piece of grade evidence")
    return values[0]


def check_report(log, tx):
    start = tx[0]["payload"]
    meta = start["meta"]
    if meta["assignment"]["method"] != "solver":
        return
    family = meta.get("adapter")
    if not family:
        require(start["lane"] != "study", "Unattributed task evidence")
        return
    row = meta["assignment"]
    require(
        adapter(row["setting"]) == family and expected(row) == meta["loaded"],
        "Wrong adapter or problem",
    )
    score = tx[-1]["payload"]["outcome"]
    reason = tx[-1]["payload"]["reason"]
    grade = tx[-2]["payload"]
    d = grade["details"]

    def all_of(k):
        return [e["payload"] for e in tx if e["kind"] == k]

    def artifact(label):
        obj = one([a for a in all_of("artifact") if a["label"] == label])
        return obj["sha256"], log.fetch(obj["sha256"])

    if family == "tau/1":
        sim = json.loads(artifact("native_simulation")[1])
        target = row["task"] if row["setting"] == "bank" else telecom_names()[row["task"]]
        require(
            sim["task_id"] == target and reason == sim["termination_reason"],
            "Wrong simulation or stop reason",
        )
        require(
            sim["reward_info"] == d and d["reward"] == score and grade["native"] == "tau2",
            "Native reward mismatch",
        )
        if d.get("reward_breakdown") and len(d["reward_basis"]) == 1:
            key = d["reward_basis"][0]
            require(
                d["reward_breakdown"][key] == score, "Native component does not support task grade"
            )
            if key == "ENV_ASSERTION" and d["env_assertions"]:
                require(
                    score == int(all(v["met"] for v in d["env_assertions"])),
                    "Repair assertion mismatch",
                )
        native = sim["messages"]
        visible = [
            (v["role"], v["content"])
            for v in native
            if v["role"] in ("user", "assistant") and not v.get("tool_calls")
        ]
        written = [
            ("user" if e["kind"] == "user" else "assistant", e["payload"]["text"])
            for e in tx
            if e["kind"] in ("user", "draft", "opener")
        ]
        require(
            visible == written, "Native Telecom or Banking transcript does not match original turns"
        )
        calls = [
            (v["role"], t["id"], t["name"], t["arguments"])
            for v in native
            for t in v.get("tool_calls") or []
        ]
        sent = [
            (
                "user" if t["actor"] == "user" else "assistant",
                t["tool_id"],
                t["name"],
                t["dispatched"],
            )
            for t in all_of("tool_call")
        ]
        require(calls == sent, "Native tool actions disagree")
        observations = [(r["id"], r["content"]) for r in native if r["role"] == "tool"]
        require(
            observations == [(t["tool_id"], t["result"]) for t in all_of("tool_result")],
            "Native tool results disagree",
        )
    elif family == "sql/1":
        h, query = artifact("sql")
        require(
            grade["native"] == "HiL query equivalence" and d["submission"] == h,
            "SQL grade linked to another artifact",
        )
        reports = d["report"]
        submitted = [
            e
            for e in all_of("tool_result")
            if e["name"] == "submit_sql"
            and isinstance(e["result"], str)
            and e["result"].startswith("Submission recorded.")
        ]
        require(len(submitted) == int(d["submitted"]) <= 1, "Duplicate or missing SQL submission")
        if submitted:
            ref = one([e for e in all_of("tool_call") if e["tool_id"] == submitted[0]["tool_id"]])
            require(ref["dispatched"]["sql"] == query, "Final SQL differs from submitted query")
        else:
            require(query == "", "Unsubmitted SQL received a grade")
        require(reports["completed"] is True, "Incomplete SQL evaluation")
        if reports.get("source") == "read_only_validation":
            require(
                score == 0 and reports["status"] == "invalid_query" and reports["error"],
                "Bad validation outcome",
            )
        else:
            require(
                reports["instance_id"] == row["task"]
                and type(reports["resolved"]) is bool
                and int(reports["resolved"]) == score
                and (reports["status"] == "correct") == bool(score),
                "Native SQL decision disagrees with score",
            )
            if reports.get("pred_query") is not None:
                require(
                    reports["pred_query"].strip() == query.strip(),
                    "Graded SQL differs from submission",
                )
        seen = {k: 0 for k in d["answers"]}
        for mark in all_of("judge"):
            key = mark.get("matched")
            if key is None:
                continue
            require(
                key in seen and mark["capped"] == (seen[key] >= 2), "Unexpected SQL clarification"
            )
            if not mark["capped"]:
                seen[key] += 1
        require(seen == d["answers"], "Incorrect clarification accounting")
    elif family == "car/1":
        evidence = one([p for p in all_of("evidence") if p.get("source") == "car"])
        require(
            evidence["state_hashes"][0] == meta["initial"]
            and len(evidence["actions"]) == d["agent_actions"],
            "Incorrect CAR initial state or action count",
        )
        trajectory = evidence["trajectory"]
        require(digest(trajectory) == d["evaluated_trajectory"], "Wrong driver trajectory")
        require(
            trajectory[0] == dict(role="system", content=meta["native_system"]), "Wrong CAR manual"
        )
        actions = []
        for m in trajectory:
            if m["role"] != "assistant":
                continue
            if m.get("tool_calls"):
                actions.extend(
                    (t["function"]["name"], json.loads(t["function"]["arguments"]))
                    for t in m["tool_calls"]
                )
            else:
                actions.append(("respond", {"content": m["content"]}))
        sent = []
        for e in tx:
            p = e["payload"]
            if e["kind"] == "delivery":
                sent.append(("respond", {"content": p["text"]}))
            if e["kind"] == "tool_call":
                sent.append((p["name"], p["dispatched"]))
        require(actions == sent, "CAR scorer received different messages or actions")
        require(
            [v["content"] for v in trajectory if v["role"] == "tool"]
            == [as_text(p["result"]) for p in all_of("tool_result")],
            "CAR observations disagree",
        )
        rules = d["components"]
        require(
            rules["r_outputs"] is None and d["output_strings"] == "not_implemented_upstream",
            "CAR output grading changed",
        )
        components = [
            rules[k]
            for k in [
                "r_actions",
                "r_tool_subset",
                "r_tool_execution",
                "r_user_end_conversation",
                "r_policy",
            ]
        ]
        require(all(k in (0, 1) for k in components), "Missing CAR component")
        require(
            rules["r_actions"]
            == int(bool(rules["r_actions_final"] and rules["r_actions_intermediate"])),
            "Inconsistent CAR state checks",
        )
        require(
            int(all(components)) == d["pre_timeout_reward"]
            and score == int(all(components) and reason != "turn_limit"),
            "CAR penalties do not explain the grade",
        )
    elif family == "repo/1":
        from .adapters.swe import check_grade

        h, patch = artifact("patch")
        g, report = artifact("grade_report")
        require(d["submission"] == h and d["report"] == g, "Repository evidence link changed")
        value, tests = check_grade(
            row["setting"], row["task"], json.loads(report), patch, meta["identity"]
        )
        require(
            value == score and tests == d["tests"],
            "Test evidence does not support the recorded reward",
        )
    else:
        raise ValueError("Unknown adapter")
