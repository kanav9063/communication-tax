"""Operator review for a broken relay near the interactive worker's wall limit.

This verifies an incomplete attempt. The provider's last response is unknown.
Neither its price nor a task outcome can be reconstructed from the transcript.
"""

from datetime import datetime

from comtax.plan import MODELS, require

RELAY_STOP = "relay-closed-near-wall-limit/1"


def verify_relay_stop(events, row, receipt):
    """Classify only a specific interrupted solver request on an offline τ worker."""
    require(
        row["setting"] in ("bank", "published", "revised")
        and receipt.get("worker_error") == "BrokenPipeError"
        and 2400 <= receipt["elapsed_s"] <= 2430
        and not receipt.get("score_count")
        and not receipt.get("restored"),
        "Different worker stop",
    )
    require(
        len(events) >= 5
        and [e["kind"] for e in events[-2:]] == ["request", "failure"]
        and not any(e["kind"] in ("failure", "finish") for e in events[:-1]),
        "Missing terminal request",
    )
    terminal = events[-1]
    duration = (
        datetime.fromisoformat(terminal["time"]) - datetime.fromisoformat(events[0]["time"])
    ).total_seconds()
    last, failure = events[-2]["payload"], terminal["payload"]
    require(
        2390 <= duration <= receipt["elapsed_s"]
        and last["role"] == failure["phase"] == "solver"
        and last["model"] == MODELS[row["model"]]["endpoint"]
        and last["call"] == failure["call"]
        and failure["code"] == "ValueError"
        and failure["message"] == "Worker closed or invalid frame"
        and failure["elapsed_ms"] > 0
        and failure.get("http") is None
        and failure.get("record") is None
        and failure["retryable"] is False,
        "Different terminal failure",
    )
    requested = [e["payload"]["call"] for e in events if e["kind"] == "request"]
    received = [e["payload"]["call"] for e in events if e["kind"] == "response"]
    bill = receipt["cost"]["total"]
    require(
        bill["requests"] == len(requested) == len(set(requested))
        and len(requested) > 1
        and requested[:-1] == received
        and bill.get("missing_response") == bill.get("unknown_cost") == 1
        and not bill.get("retry_calls")
        and bill["usd_known"] >= 0,
        "Different unpriced provider gap",
    )
    return RELAY_STOP
