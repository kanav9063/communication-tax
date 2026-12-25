"""Use native CAR vehicle actions, scripted driver controls and scripted policy verdicts."""

import json
import sys
from collections import Counter
from pathlib import Path

from comtax.adapters.car import load, run
from comtax.audit import inspect
from comtax.fixture import call
from comtax.ledger import Ledger, digest
from comtax.plan import episode, require
from comtax.scripted_wire import WireScript as Script

DRAFT = "I have finished adjusting your settings. Please let me know if you need another change."
EDIT = "I adjusted your settings."


def driver(control):
    return json.dumps(
        dict(
            reasoning_if_continue_or_stop="scripted",
            user_message="Please complete the request.",
            conversation_control_keyword=control,
        )
    )


def challenge(
    task,
    log,
    root,
    mock,
    arm,
    allow=True,
    control="STOP",
    change=None,
    model="gemma",
    script_class=Script,
):
    row = episode("car", model, arm, task.task_id, 2 if change else 1)
    calls = [[call("t" + str(i), a.name, **a.kwargs)] for i, a in enumerate(task.actions)]
    if change == "batch_last":
        require(
            [a.name for a in task.actions[-2:]] == ["set_fog_lights", "set_head_lights_high_beams"],
            "Unexpected sequence",
        )
        calls = calls[:-2] + [calls[-2] + calls[-1]]
    elif change:
        calls.insert(0, [call("check", change)])
    extra = int(bool(change) and change != "batch_last")
    terminal = any(a.name == "call_phone_by_number" for a in task.actions)
    editor = arm.endswith("silent")
    script = script_class(
        solver=calls + [DRAFT],
        communicator=[EDIT],
        simulator=[driver("CONTINUE"), driver(control)],
        grader=[json.dumps(dict(reasoning="fixture", policy_followed=allow))] * 30,
    )
    aid = run(
        log,
        row,
        script,
        dict(purpose="CAR native state and scripted policy routing"),
        root=root,
        mock=mock,
    )
    review = inspect(log, aid)
    require(review["status"] == "complete", review.get("reason", "Missing completion"))
    native = log.trace(aid)
    [proof] = [x["payload"] for x in native if x["kind"] == "evidence"]
    require(
        len(proof["actions"]) == len(task.actions) + extra + (0 if terminal else 1),
        "Reference appended",
    )
    require(
        len([x for x in native if x["kind"] == "tool_call"]) == len(task.actions) + extra,
        "Wrong tool count",
    )
    if not terminal:
        msg = EDIT if editor else DRAFT
        require(
            proof["trajectory"][-1]["content"] == msg
            and proof["actions"][-1]["kwargs"]["content"] == msg,
            "Policy received a draft",
        )
        require(
            next(v for v in script.seen if v["role"] == "solver")["messages"][1]["role"] == "user",
            "Driver opener leaked",
        )
        driver_calls = [v for v in script.seen if v["role"] == "simulator"]
        require(
            len(driver_calls) == 2 and driver_calls[-1]["messages"][-1]["content"] == msg,
            "Driver saw different words",
        )
        for j in (r for r in script.seen if r["role"] == "grader"):
            require(msg in j["messages"][-1]["content"], "Incorrect policy input")
    components = native[-2]["payload"]["details"]["components"]
    require(
        components["r_actions"]
        == components["r_tool_subset"]
        == components["r_tool_execution"]
        == 1,
        "Unexpected state or tool issue",
    )
    automatic = components["policy_aut_errors"]
    if control == "STOP":
        should_pass = (allow or not review["calls"].get("grader")) and not automatic
        require(review["outcome"] == int(should_pass), "Unexpected native score on scripted flow")
    else:
        require(terminal or review["outcome"] == 0, "Driver failure counted as success")
    return proof["state_hashes"], review["calls"].get("grader", 0), terminal, automatic


def verify(root, mock, out, n):
    stats = Counter()
    signatures = {}
    exceptions = {}
    with Ledger(out) as log:
        for split in ["test", "train"]:
            for task in load(root, split)[: n or None]:
                a = challenge(task, log, root, mock, "base")
                b = challenge(task, log, root, mock, "cap10-silent")
                require(a == b, "Editing a scripted response changed the evaluator, reset or state")
                stats["pairs"] += 1
                stats["terminal_tools"] += int(a[2])
                stats["scripted_policy_verdicts"] += a[1] + b[1]
                signatures[task.task_id] = a[0]
                if a[3]:
                    exceptions[task.task_id] = list(a[3])
                    stats["reference_with_policy_error"] += 1
                    change = {
                        "base_26": "get_climate_settings",
                        "base_44": "get_exterior_lights_status",
                        "base_92": "batch_last",
                    }[task.task_id]
                    changed = challenge(task, log, root, mock, "base", change=change)
                    require(
                        not changed[3] and changed[0] == a[0],
                        "Changed action path failed to isolate policy",
                    )
                    stats[
                        "resolved_by_batch" if change == "batch_last" else "resolved_by_added_check"
                    ] += 1
                    stats["scripted_policy_verdicts"] += changed[1]
                if a[1] and not a[3] and not stats["reject_policy"]:
                    c = challenge(task, log, root, mock, "cap10", allow=False)
                    stats["scripted_policy_verdicts"] += c[1]
                    stats["reject_policy"] += 1
                if not a[2] and not stats["reject_driver"]:
                    c = challenge(task, log, root, mock, "bare", control="OUT_OF_SCOPE")
                    stats["scripted_policy_verdicts"] += c[1]
                    stats["reject_driver"] += 1
        if not n:
            require(set(exceptions) == {"base_26", "base_44", "base_92"}, "Recheck policy drift")
        stats["attempts"] = len(log.attempts())
        log.quick_check()
    return dict(
        counts=dict(stats),
        reference_policy_errors=exceptions,
        states=digest(signatures),
        live_calls=0,
        scope="Native CAR Base tooling and policy code. Driver and judge responses scripted.",
    )


if __name__ == "__main__":
    report = verify(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))
    print(json.dumps(report))
    if len(sys.argv) > 5:
        Path(sys.argv[5]).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
