"""Verify an unfinished offline shell dispatch without attributing a cause."""

import re
from datetime import datetime

from comtax.plan import MODELS, require

UNFINISHED_COMMAND = "offline-workspace-unfinished/1"


EARLY_DISPATCH_END = "offline-workspace-early-end/1"


def _recorded_checkout(value):
    """A fingerprint emitted by observe_checkout, without file contents."""
    return (
        isinstance(value, dict)
        and value.get("available") is True
        and set(value) == {"available", "tracked", "tracked_dirty", "new_paths", "untracked"}
        and all(
            isinstance(value[k], str) and re.fullmatch("[a-f0-9]{64}", value[k])
            for k in ("tracked", "new_paths")
        )
        and type(value["tracked_dirty"]) is bool
        and type(value["untracked"]) is int
        and value["untracked"] >= 0
    )


def _completed_commands(prefix, tools, stopped):
    """Account for each command before the interrupted dispatch, in order."""
    ids = [item["id"] for item in tools]
    require(len(ids) == len(set(ids)) and stopped in ids, "Unexpected batch identifiers")
    pos = 0
    for tool in tools[: ids.index(stopped)]:
        require(pos < len(prefix) and prefix[pos]["kind"] == "tool_call", "Missing earlier command")
        call = prefix[pos]["payload"]
        require(call["tool_id"] == tool["id"], "Earlier command out of order")
        pos += 1
        snapshot = pos < len(prefix) and prefix[pos]["kind"] == "diagnostic"
        if snapshot:
            diagnostic = prefix[pos]["payload"]
            require(
                tool["name"] == "run_shell"
                and call.get("actor") == "solver"
                and call.get("name") == tool["name"]
                and call.get("dispatched") == call.get("arguments") == tool["arguments"]
                and set(diagnostic) == {"source", "step", "before", "after"}
                and diagnostic["source"] == "checkout_change"
                and type(diagnostic["step"]) is int
                and diagnostic["step"] >= 0
                and _recorded_checkout(diagnostic["before"])
                and _recorded_checkout(diagnostic["after"]),
                "Invalid intervening checkout fingerprint",
            )
            pos += 1
        require(
            pos < len(prefix) and prefix[pos]["kind"] == "tool_result",
            "Missing earlier tool result",
        )
        result = prefix[pos]["payload"]
        require(result["tool_id"] == tool["id"], "Mismatched earlier result")
        if snapshot:
            require(
                result.get("actor") == "solver"
                and result.get("name") == tool["name"]
                and "result" in result,
                "Unverified previous shell result",
            )
        pos += 1
    require(pos == len(prefix), "Extra events before the unfinished dispatch")


def verify_workspace_stop(events, row, *, early=False):
    """Operator only. A 90s dispatch can also terminate on a container exit."""
    require(
        row["setting"] in ("verified", "opening", "dialogue", "pro") and row["method"] == "solver",
        "Not an offline solve",
    )
    require(
        len(events) >= 6 and [e["kind"] for e in events[-2:]] == ["tool_call", "failure"],
        "Unexpected checkout stop",
    )
    event, failure = events[-2:]
    call, stop = event["payload"], failure["payload"]
    require(
        stop
        == dict(
            phase="environment",
            code="Incomplete",
            message="Workspace command did not finish",
            retryable=False,
            tool_id=call["tool_id"],
        ),
        "Wrong failure",
    )
    require(
        call["name"] == "run_shell"
        and call["actor"] == "solver"
        and call["arguments"] == call["dispatched"]
        and set(call["arguments"]) == {"command"}
        and isinstance(call["arguments"]["command"], str)
        and call["arguments"]["command"].strip(),
        "Unverified command",
    )
    elapsed = (
        datetime.fromisoformat(failure["time"]) - datetime.fromisoformat(event["time"])
    ).total_seconds()
    if early:
        # The recorded error alone cannot distinguish e.g. a container exit
        # from a shell deadline. Do not report this as a 90-second timeout.
        require(0 < elapsed < 89.5, "Not an early end")
    else:
        require(89.5 <= elapsed <= 105, "Stop outside the full command window")
    idx = next((i for i in range(len(events) - 3, 1, -1) if events[i]["kind"] == "batch"), None)
    require(
        idx is not None
        and [e["kind"] for e in events[idx - 2 : idx + 1]] == ["request", "response", "batch"],
        "Missing originating call",
    )
    req, res, batch = [e["payload"] for e in events[idx - 2 : idx + 1]]
    require(
        req["call"] == res["call"]
        and req["role"] == res["role"] == batch["actor"] == "solver"
        and req["model"] == res["model"] == MODELS[row["model"]]["endpoint"],
        "Solver mismatch",
    )
    require(
        res["tools"] == batch["tools"]
        and [t for t in res["tools"] if t["id"] == call["tool_id"]]
        == [dict(id=call["tool_id"], name="run_shell", arguments=call["arguments"])],
        "Different requested tool",
    )
    _completed_commands(events[idx + 1 : -2], res["tools"], call["tool_id"])
    return EARLY_DISPATCH_END if early else UNFINISHED_COMMAND


SEAL_INTERRUPTED = "offline-patch-seal-interrupted/1"
SEAL_LIMIT = "offline-patch-recording-limit/1"
SEAL_FAILED = "offline-patch-seal-nonzero/1"
SEAL_QUARANTINE = "offline-patch-quarantined/1"
SEAL_ERRORS = {
    "Potential credential, payload quarantined before logging": SEAL_QUARANTINE,
    "Workspace command did not finish": SEAL_INTERRUPTED,
    "Command output exceeded recording limit": SEAL_LIMIT,
    "Checkout setup or sealing command failed": SEAL_FAILED,
}


def verify_seal_stop(events, row):
    """A final checkout fingerprint was logged, but no patch was returned.

    Keep the fingerprint as evidence. Neither the turn nor the evaluator
    may be replayed from an unsealed checkout.
    """
    require(
        row["setting"] in ("verified", "opening", "dialogue", "pro") and row["method"] == "solver",
        "Not an offline solve",
    )
    require(
        len(events) >= 7
        and [e["kind"] for e in events[-6:]]
        == ["request", "response", "batch", "tool_call", "diagnostic", "failure"],
        "Missing submission chain",
    )
    req, res, batch, call, diag, stop = [e["payload"] for e in events[-6:]]
    message = stop.get("message")
    require(isinstance(message, str) and message in SEAL_ERRORS, "Unexpected seal error")
    require(
        req["role"] == res["role"] == batch["actor"] == call["actor"] == "solver"
        and req["call"] == res["call"]
        and req["model"] == res["model"] == MODELS[row["model"]]["endpoint"]
        and call["name"] == "finish_work"
        and call["arguments"] == call["dispatched"] == {}
        and batch["tools"]
        == res["tools"]
        == [dict(id=call["tool_id"], name="finish_work", arguments={})],
        "Wrong submission",
    )
    # Review the rejection receipt alone. Never read or regenerate the payload.
    quarantine = SEAL_ERRORS[message] == SEAL_QUARANTINE
    if quarantine:
        require(
            diag.get("files", {}).get("available") is True
            and not any(e["kind"] in ("artifact", "grade", "finish") for e in events),
            "Unexpected evidence after a quarantined submission",
        )
    require(
        diag["source"] == "checkout_final"
        and isinstance(diag["files"], dict)
        and isinstance(diag["files"].get("available"), bool)
        and stop
        == dict(
            phase="environment",
            code="ValueError" if quarantine else "Incomplete",
            message=message,
            retryable=False,
            tool_id=call["tool_id"],
        ),
        "Other end to submission",
    )
    return SEAL_ERRORS[message]
