"""Reproduce an unknown HiL clarification key from the sealed grader exchange.

Never correct a key, synthesize a clarification or mark an SQL outcome.
"""

import json

from comtax.plan import STUDY, require
from comtax.protocol import Clarifications
from comtax.vertex import parse

UNKNOWN_BLOCKER = "hil-judge-unknown-blocker/1"


def verify_clarification_stop(events, row, original, restored):
    require(
        row["setting"] == "hil"
        and [e["kind"] for e in events[-4:]] == ["tool_call", "request", "response", "failure"],
        "Missing clarification decision",
    )
    call, req, res, err = [e["payload"] for e in events[-4:]]
    require(
        call["actor"] == "solver"
        and call["name"] == "ask_human"
        and call["tool_id"]
        and call["tool_id"] == err["tool_id"]
        and req["role"] == res["role"] == "grader"
        and req["model"] == res["model"] == STUDY["simulator"]["endpoint"]
        and req["call"] == res["call"]
        and req["body"]["provider"] == "claude",
        "Unlinked clarification",
    )
    require(
        err["phase"] == "environment"
        and err["code"] == "ValueError"
        and err["retryable"] is False
        and err["message"] == "Judge selected a nonexistent blocker",
        "Wrong failure",
    )
    raw = res["raw"]
    require(
        raw["model"] == req["model"] and raw["stop_reason"] == res["stop"] == "end_turn",
        "Unfinished judge decision",
    )
    parsed, _ = parse(raw, req["model"], "grader", res["call"])
    require(
        parsed.text == res["text"]
        and not parsed.tools
        and not res["tools"]
        and parsed.usage == res["usage"],
        "Grader response mismatch",
    )
    hashes = [
        e["payload"]["sha256"]
        for e in events
        if e["kind"] == "artifact" and e["payload"]["label"] == "task_reference"
    ]
    require(len(hashes) == 1, "Missing task reference")
    source = original.fetch(hashes[0])
    require(source == restored.fetch(hashes[0]), "Different saved question registry")
    tracker = Clarifications(json.loads(source)["judge_only"])
    prompt = req["messages"][-1]["content"]
    require(
        req["messages"][-1]["role"] == "user"
        and call["dispatched"]["question"].strip() in prompt
        and all("BLOCKER: " + k in prompt for k in tracker.blockers),
        "Unexpected clarification prompt",
    )
    try:
        tracker.process(parsed.text)
    except ValueError as exc:
        require(str(exc) == err["message"], "Different replay failure")
        return UNKNOWN_BLOCKER
    raise ValueError("Grader decision was valid")
