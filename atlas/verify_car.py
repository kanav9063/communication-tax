"""Offline CAR-bench state and required-tool checks, using the native environment and graders.
Tests the deterministic components only. No policy LLM or live user is invoked.
"""

import contextvars
import json
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from comtax.adapters.car import env, fresh, load, mock_data, tool_execution_errors_during_runtime
from comtax.ledger import digest
from comtax.plan import require


def case(idx, split, reference):
    e = fresh(idx, split)
    state = e.state_hashes[0]
    if reference:
        for action in e.task.actions:
            require(action.name in e.tools_map, "Reference tool missing")
            e.step(action, [])
            e._record_state_hash_if_needed()
    before = len(e.actions)
    errors = len(tool_execution_errors_during_runtime.get())
    res = e.calculate_reward([])
    # Upstream reference replay mutates e.actions. Use the frozen list in the returned result.
    require(len(res.actions) == before, "Scorer mixed reference and actual actions")
    return dict(
        state=state,
        actions=before,
        errors=errors,
        passed=res.reward == 1,
        final=res.info.r_actions_final == 1,
        state_pass=res.info.r_actions == 1,
        tools_pass=res.info.r_tool_subset == 1,
        after=len(e.actions),
        tools=digest(e.tools_info),
    )


def run(root, mock, limit):
    result = {
        "splits": {},
        "registered_tools": len(env.ALL_TOOLS),
        "policy_judge": "untested",
        "unexpected": [],
    }
    initial = {}
    with patch.object(mock_data, "_resolve_data_directory", return_value=str(mock)):
        for split in ["test", "train"]:
            tasks = load(root, split)
            c = Counter()
            with patch.object(env, "_load_tasks", return_value=tasks):
                for idx, t in enumerate(tasks[: limit or None]):
                    a, b = [
                        contextvars.Context().run(case, idx, split, ref) for ref in (True, False)
                    ]
                    require(
                        a["state"] == b["state"] and a["tools"] == b["tools"], "CAR reset drift"
                    )
                    initial[t.task_id] = a["state"]
                    c["n"] += 1
                    c["reference_actions"] += a["actions"]
                    c["reference_errors"] += a["errors"]
                    c["scorer_appends_actions"] += int(a["after"] > a["actions"])
                    for key in ("state_pass", "tools_pass", "passed", "final"):
                        c["reference_" + key] += a[key]
                        c["noop_" + key] += b[key]
                    if not a["passed"] or b["passed"] or a["errors"]:
                        result["unexpected"].append(t.task_id)
            result["splits"][split] = dict(c)
    result["states"] = digest(initial)
    return result


if __name__ == "__main__":
    result = run(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
    print(json.dumps(result, sort_keys=True))
    if len(sys.argv) > 4:
        Path(sys.argv[4]).write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    require(not result["unexpected"], "CAR preflight failed")
