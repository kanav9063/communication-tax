"""Identify a specific incomplete model output without repairing or retrying it.

The default admission policy accepts only an accounted no-action response.
A simulator or editor refusal stops that group and requires separate operator review.
Keep the failed record and do not replay, change the input or assign a grade.
"""

from pathlib import Path

from comtax.audit import inspect
from comtax.ledger import Ledger, digest
from comtax.plan import MODELS, by_id, require
from ops.clarification_stop import UNKNOWN_BLOCKER, verify_clarification_stop
from ops.lineage import expense, targets
from ops.missing_action import MISSING_ACTION, verify_missing_action
from ops.packets import check_job
from ops.relay_stop import RELAY_STOP, verify_relay_stop
from ops.workspace_stop import (
    EARLY_DISPATCH_END,
    SEAL_FAILED,
    SEAL_INTERRUPTED,
    SEAL_LIMIT,
    SEAL_QUARANTINE,
    UNFINISHED_COMMAND,
    verify_seal_stop,
    verify_workspace_stop,
)

TOKEN_LIMIT = "provider-reasoning-only-token-limit/1"
REASONING_ONLY = "provider-stop-without-text-or-action/1"


THINKING_LIMIT = "provider-thinking-budget-without-action/1"


def verify_thinking_limit(events):
    """Check the native Gemini response before classifying a zero-delivery stop."""
    require(
        len(events) >= 4 and [v["kind"] for v in events[-3:]] == ["request", "response", "failure"],
        "Unexpected terminal events",
    )
    req, res, failure = [e["payload"] for e in events[-3:]]
    require(
        req["call"] == res["call"] == failure["call"]
        and req["role"] == res["role"] == failure["phase"]
        and req["role"] in ("solver", "communicator")
        and req["model"] == res["model"] == "gemini-4-neon"
        and req["body"]["provider"] == "gemini",
        "Broken Neon linkage",
    )
    require(
        failure["message"] == "Provider stopped response: MAX_TOKENS"
        and failure["code"] == "Incomplete"
        and failure["retryable"] is False
        and failure.get("http") is None
        and not res["text"]
        and not res["tools"],
        "Different Neon stop",
    )
    cfg = req["body"]["payload"]["generationConfig"]
    limit = cfg["maxOutputTokens"]
    raw = res["raw"]
    native = raw["usageMetadata"]
    require(
        type(limit) is int
        and limit > 0
        and native.get("candidatesTokenCount", 0) == 0
        and limit
        == native["thoughtsTokenCount"]
        == res["usage"]["thinking"]
        == res["usage"]["output"]
        and native["promptTokenCount"] == res["usage"]["input"]
        and native["totalTokenCount"] == native["promptTokenCount"] + limit,
        "Neon usage mismatch",
    )
    [candidate] = raw["candidates"]
    parts = candidate["content"]["parts"]
    require(
        candidate["finishReason"] == res["stop"] == "MAX_TOKENS"
        and res["reasoning"]["status"] == "summary"
        and res["reasoning"]["blocks"]
        and parts
        and all(
            set(p) == {"text", "thought"}
            and p["thought"] is True
            and isinstance(p["text"], str)
            and p["text"].strip()
            for p in parts
        ),
        "Missing summary or usable output",
    )
    return THINKING_LIMIT


EMPTY_GEMMA = "gemma-empty-stop-single-token/1"


def verify_stop(events, *, reviewed_empty=False):
    require(
        len(events) >= 4 and [e["kind"] for e in events[-3:]] == ["request", "response", "failure"],
        "Unexpected terminal events",
    )
    request, response, error = [e["payload"] for e in events[-3:]]
    require(
        request["call"] == response["call"] == error["call"]
        and request["role"] == response["role"] == error["phase"] == "solver",
        "Broken terminal linkage",
    )
    limited = response["stop"] == "length"
    if limited:
        limit = request.get("body", {}).get("payload", {}).get("max_tokens")
        require(
            type(limit) is int
            and limit > 0
            and limit
            == response["usage"]["output"]
            == response["raw"]["usage"]["completion_tokens"],
            "Length accounting mismatch",
        )
    require(
        error["message"] == ("Provider stopped response: length" if limited else "Empty response")
        and error["code"] == "Incomplete"
        and error.get("http") is None
        and error.get("retryable") is False,
        "Different failure class",
    )
    require(
        response["stop"] in ("stop", "length")
        and not response["text"]
        and not response["tools"]
        and response["model"] == request["model"],
        "Usable output or different stop",
    )
    [choice] = response["raw"]["choices"]
    msg = choice["message"]
    require(
        choice["finish_reason"] == response["stop"] and msg["role"] == "assistant",
        "Different raw finish",
    )
    require(
        msg["content"] is None
        and msg.get("tool_calls") is None
        and not msg.get("function_call")
        and not msg.get("refusal"),
        "Raw text or action may have been lost",
    )
    if reviewed_empty:
        # The provider can bill a single stop token and return no content at all.
        # This is distinct from generation consumed by a returned reasoning block.
        native = response["raw"]["usage"]
        usage = response["usage"]
        require(
            not limited
            and request["model"] == MODELS["gemma"]["endpoint"]
            and request["body"]["provider"] == "maas"
            and msg == dict(role="assistant", content=None, reasoning_content=None, tool_calls=None)
            and response["reasoning"] == dict(status="not_returned")
            and response["text"] == ""
            and response["tools"] == []
            and choice["index"] == 0
            and type(native["completion_tokens"]) is int
            and native["completion_tokens"] == usage["output"] == 1
            and native["prompt_tokens"] == usage["input"] > 0
            and native["total_tokens"] == usage["input"] + 1
            and usage["thinking"] == 0,
            "Different empty Gemma response",
        )
        return EMPTY_GEMMA
    require(
        response["reasoning"]["status"] == "returned" and response["reasoning"]["blocks"],
        "No returned reasoning",
    )
    require(
        isinstance(msg["reasoning_content"], str) and msg["reasoning_content"].strip(),
        "No raw reasoning",
    )
    return TOKEN_LIMIT if limited else REASONING_ONLY


CLAUDE_LIMIT = "provider-output-limit-without-action/1"
CLAUDE_EMPTY = "provider-end-turn-without-action/1"


def verify_claude_limit(events):
    """Usage and finish state are observable even when private reasoning is withheld."""
    require(
        len(events) >= 4 and [v["kind"] for v in events[-3:]] == ["request", "response", "failure"],
        "Unexpected terminal events",
    )
    req, res, failure = [e["payload"] for e in events[-3:]]
    raw = res["raw"]
    require(
        req["role"] == res["role"] == failure["phase"]
        and req["role"] in ("solver", "communicator")
        and req["call"] == res["call"] == failure["call"]
        and req["body"]["provider"] == "claude"
        and raw["model"] == req["model"] == res["model"]
        and raw["role"] == "assistant",
        "Different Claude response",
    )
    limit = req["body"]["payload"]["max_tokens"]
    empty = res["stop"] == "end_turn"
    actual = res["usage"]["output"]
    require(
        type(limit) is int
        and limit > 0
        and type(actual) is int
        and actual == raw["usage"]["output_tokens"]
        and (0 < actual < limit if empty else actual == limit)
        and raw["stop_reason"] == res["stop"] == ("end_turn" if empty else "max_tokens")
        and not raw.get("stop_details")
        and failure["message"]
        == ("Empty response" if empty else "Provider stopped response: max_tokens")
        and failure["code"] == "Incomplete"
        and failure["retryable"] is False
        and failure.get("http") is None,
        "Claude output limit mismatch",
    )
    require(
        not res["text"]
        and not res["tools"]
        and raw["content"]
        and all(
            c["type"] == "thinking"
            and set(c) <= {"type", "thinking", "signature"}
            and not c.get("thinking")
            for c in raw["content"]
        )
        and res["reasoning"]["status"] == "not_returned",
        "Unexpected raw Claude content",
    )
    return CLAUDE_EMPTY if empty else CLAUDE_LIMIT


CHECKS = {
    "neon": verify_thinking_limit,
    "gemma": verify_stop,
    "haiku": verify_claude_limit,
    "opus": verify_claude_limit,
}


SIMULATOR_REFUSAL = "simulator-refusal/1"
SIMULATOR_FRAGMENT = "simulator-refusal-with-undelivered-fragment/1"


COMMUNICATOR_FRAGMENT = "communicator-refusal-with-undelivered-fragment/1"


def verify_simulator_refusal(events):
    from comtax.plan import STUDY

    return _verify_refusal(events, "simulator", STUDY["simulator"]["endpoint"])


def verify_editor_refusal(events, row):
    """Prove who refused, which draft they saw and that it was never sent."""
    require(len(events) >= 5 and events[-4]["kind"] == "draft", "Missing editor draft")
    draft = events[-4]["payload"]["text"]
    request = events[-3]["payload"]
    require(
        draft.strip()
        and request["tools"] == []
        and request["messages"][-1] == {"role": "user", "content": draft}
        and request["body"]["payload"]["messages"]
        == [{"role": "user", "content": [{"type": "text", "text": draft}]}],
        "Different editor input",
    )
    return _verify_refusal(events, "communicator", MODELS[row["model"]]["endpoint"])


def _verify_refusal(events, role, endpoint):
    """A distinct missing outcome, always outside automatic continuation."""
    require(
        len(events) >= 4 and [x["kind"] for x in events[-3:]] == ["request", "response", "failure"],
        "Unlinked refusal",
    )
    req, res, err = [x["payload"] for x in events[-3:]]
    raw = res["raw"]
    require(
        req["call"] == res["call"] == err["call"]
        and req["role"] == res["role"] == err["phase"] == role
        and req["body"]["provider"] == "claude"
        and req["model"] == res["model"] == raw["model"] == endpoint
        and raw["role"] == "assistant",
        "Unexpected participant",
    )
    require(
        res["stop"] == raw["stop_reason"] == "refusal"
        and (raw.get("stop_details") or {}).get("type") == "refusal"
        and err["message"] == "Provider stopped response: refusal"
        and err["code"] == "Incomplete"
        and err["retryable"] is False
        and err.get("http") is None,
        "Unverified refusal",
    )
    usage = raw["usage"]
    count = usage["output_tokens"]
    require(
        type(count) is int
        and res["usage"]["output"] == count
        and res["usage"]["input"]
        == usage["input_tokens"]
        + usage.get("cache_read_input_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0)
        and not res["tools"],
        "Output or usage mismatch",
    )
    require(role == "simulator" or (count > 0 and res["text"]), "Missing editor fragment")
    # A partial reply never reached the other participant. Preserve the raw
    # fragment for inspection. This is neither a delivery nor a task grade.
    if count > 0 and not res["text"] and raw["content"] == [dict(type="thinking", thinking="")]:
        # Some refused responses charge output tokens but have only an
        # empty provider marker. Retain the bill, with no delivered turn.
        return SIMULATOR_REFUSAL
    if count > 0:
        require(
            isinstance(res["text"], str)
            and res["text"].strip()
            and raw["content"] == [dict(type="text", text=res["text"])],
            "Unverified refusal fragment",
        )
        return COMMUNICATOR_FRAGMENT if role == "communicator" else SIMULATOR_FRAGMENT
    require(count == 0 and not res["text"] and raw["content"] == [], "Unexpected refusal content")
    return SIMULATOR_REFUSAL


PARTIAL_OUTPUT = "provider-length-with-unexecuted-output/1"


def verify_partial_gemma(events):
    """Check the truncated raw response. Never execute a partial tool request.

    The existing runner rejects length stops before tool execution. This
    classification needs a manual acknowledgement even after successful replay.
    """
    from comtax.vertex import parse

    require(
        len(events) >= 4 and [e["kind"] for e in events[-3:]] == ["request", "response", "failure"],
        "Unexpected terminal events",
    )
    req, res, err = [e["payload"] for e in events[-3:]]
    require(
        req["call"] == res["call"] == err["call"]
        and req["role"] == res["role"] == err["phase"] == "solver"
        and req["body"]["provider"] == "maas"
        and req["model"] == res["model"] == MODELS["gemma"]["endpoint"]
        and err["message"] == "Provider stopped response: length"
        and err["code"] == "Incomplete"
        and err.get("http") is None
        and err["retryable"] is False,
        "Unexpected terminal linkage",
    )
    limit = req["body"]["payload"]["max_tokens"]
    usage = res["raw"]["usage"]
    require(
        type(limit) is int
        and limit > 0
        and limit == res["usage"]["output"] == usage["completion_tokens"]
        and usage["prompt_tokens"] == res["usage"]["input"] > 0
        and usage["total_tokens"] == usage["prompt_tokens"] + limit,
        "Incomplete usage",
    )
    replay, _ = parse(res["raw"], req["model"], "solver", 0)
    require(
        res["stop"] == "length"
        and (res["tools"] or res["text"].strip())
        and all(
            res[k] == getattr(replay, k) for k in ("text", "tools", "stop", "usage", "reasoning")
        )
        and not res["raw"]["choices"][0]["message"].get("refusal"),
        "Mismatched partial output",
    )
    return PARTIAL_OUTPUT


def verify_partial_claude(events, model):
    """Check a refused-by-runner, fully accounted partial reply without accepting it."""
    from comtax.vertex import parse

    require(
        len(events) >= 4
        and [e["kind"] for e in events[-3:]] == ["request", "response", "failure"]
        and model in ("haiku", "opus"),
        "Unexpected terminal events or model",
    )
    req, res, err = [e["payload"] for e in events[-3:]]
    require(
        req["call"] == res["call"] == err["call"]
        and req["role"] == res["role"] == err["phase"]
        and req["role"] in ("solver", "communicator")
        and req["body"]["provider"] == "claude"
        and req["model"] == res["model"] == res["raw"]["model"] == MODELS[model]["endpoint"]
        and err["message"] == "Provider stopped response: max_tokens"
        and err["code"] == "Incomplete"
        and err.get("http") is None
        and err["retryable"] is False,
        "Not a solver or editor truncation",
    )
    limit = req["body"]["payload"]["max_tokens"]
    replay, _ = parse(res["raw"], req["model"], req["role"], 0)
    require(
        type(limit) is int
        and limit > 0
        and limit == res["usage"]["output"] == res["raw"]["usage"]["output_tokens"]
        and res["usage"]["input"] > 0
        and not res["raw"].get("stop_details")
        and res["stop"] == "max_tokens"
        and (res["tools"] or res["text"].strip())
        and all(
            res[k] == getattr(replay, k) for k in ("text", "tools", "stop", "usage", "reasoning")
        ),
        "Unverified partial output",
    )
    return PARTIAL_OUTPUT


EMPTY_CLAUDE = "provider-empty-content-array/1"
EMPTY_SIMULATOR_MARKER = "provider-empty-simulator-marker/1"


def verify_empty(events, model):
    """Use the simulator's registered endpoint even when the solver is Gemma."""
    require(
        len(events) >= 4 and events[-3]["kind"] == "request",
        "Missing terminal model request",
    )
    if model == "gemma" and events[-3]["payload"]["role"] != "simulator":
        return verify_stop(events, reviewed_empty=True)
    return verify_empty_claude(events, model)


def verify_empty_claude(events, model):
    """The response names an end state but contains no action or text at all."""
    from comtax.plan import STUDY
    from comtax.vertex import parse

    require(
        len(events) >= 4 and [v["kind"] for v in events[-3:]] == ["request", "response", "failure"],
        "Unexpected terminal events",
    )
    req, res, err = [v["payload"] for v in events[-3:]]
    role = req["role"]
    expected = STUDY["simulator"]["endpoint"] if role == "simulator" else MODELS[model]["endpoint"]
    raw = res["raw"]
    # A tool stop can contain an empty placeholder with no text or action.
    # Restrict this record type to the registered simulator, on manual review.
    marker = (
        role == "simulator"
        and raw.get("type") == "message"
        and raw.get("role") == "assistant"
        and raw.get("stop_reason") == "tool_use"
        and raw.get("stop_sequence") is None
        and raw["content"] == [{"type": "thinking", "thinking": ""}]
        and not any(raw.get(k) for k in ("tool_calls", "function_call", "refusal"))
        and bool(req.get("tools"))
        and res.get("reasoning", {}).get("status") == "not_returned"
    )
    require(
        req["call"] == res["call"] == err["call"]
        and role == res["role"] == err["phase"]
        and role in ("solver", "simulator", "communicator")
        and req["body"]["provider"] == "claude"
        and expected == req["model"] == res["model"] == raw["model"]
        and (raw["content"] == [] or marker)
        and raw.get("stop_details") is None
        and res["stop"] in ("tool_use", "end_turn")
        and err["code"] == "Incomplete"
        and err["message"] == "Empty response"
        and err.get("http") is None
        and err["retryable"] is False,
        "Failed to confirm a genuinely empty model response",
    )
    replay, _ = parse(raw, expected, role, 0)
    limit = req["body"]["payload"]["max_tokens"]
    require(
        type(limit) is int
        and 0 < res["usage"]["output"] < limit
        and res["usage"]["input"] > 0
        and all(
            res[k] == getattr(replay, k) for k in ("usage", "stop", "text", "tools", "reasoning")
        )
        and not res["tools"]
        and not res["text"],
        "Unverified raw output or cost",
    )
    return EMPTY_SIMULATOR_MARKER if marker else EMPTY_CLAUDE


READ_TIMEOUT = "provider-read-timeout/1"
RATE_LIMIT = "provider-rate-limited/1"
SERVICE_UNAVAILABLE = "provider-unavailable-503/1"
UNPRICED = (READ_TIMEOUT, RATE_LIMIT, SERVICE_UNAVAILABLE, RELAY_STOP)


def verify_timeout(events, total):
    return _verify_gap(events, total, READ_TIMEOUT)


def verify_rate_limit(events, total):
    return _verify_gap(events, total, RATE_LIMIT)


def verify_unavailable(events, total):
    return _verify_gap(events, total, SERVICE_UNAVAILABLE)


def _verify_gap(events, total, kind):
    """Preserve one unanswered provider request as unpriced and ungraded.

    A production timeout can occur after remote execution. An operator must
    review it and the client must never repeat it as if no request were sent.
    """
    require(
        len(events) >= 3 and [x["kind"] for x in events[-2:]] == ["request", "failure"],
        "Not a terminal unanswered request",
    )
    message, http = {
        READ_TIMEOUT: ("Vertex request failed (ReadTimeout)", None),
        RATE_LIMIT: ("Vertex returned HTTP 429", 429),
        SERVICE_UNAVAILABLE: ("Vertex returned HTTP 503", 503),
    }[kind]
    request, failure = (x["payload"] for x in events[-2:])
    asked = [x["payload"]["call"] for x in events if x["kind"] == "request"]
    received = [x["payload"]["call"] for x in events if x["kind"] == "response"]
    require(
        request["call"] == failure["call"]
        and request["role"] == failure["phase"]
        and failure["code"] == "ProviderFailure"
        and failure["message"] == message
        and failure.get("http") == http
        and failure["retryable"] is True
        and failure["elapsed_ms"] > 0,
        "Different transport failure",
    )
    require(
        total["requests"] == len(asked)
        and len(set(asked)) == len(asked)
        and received == asked[:-1]
        and total.get("missing_response") == total.get("unknown_cost") == 1
        and not total.get("retry_calls")
        and total["usd_known"] >= 0,
        "Different usage gap",
    )
    return kind


def reviewed(folder, frozen):
    """Require the exact independent replay corresponding to the saved decision."""
    label = frozen.get("classification")
    if label == MISSING_ACTION:
        return incident(folder, reviewed_missing_action=True)
    if label == UNKNOWN_BLOCKER:
        return incident(folder, reviewed_clarification=True)
    if label in (SEAL_INTERRUPTED, SEAL_LIMIT, SEAL_FAILED, SEAL_QUARANTINE):
        return incident(folder, reviewed_seal=True)
    if label == COMMUNICATOR_FRAGMENT:
        return incident(folder, reviewed_editor_refusal=True)
    if label == EARLY_DISPATCH_END:
        return incident(folder, reviewed_early_end=True)
    if label == UNFINISHED_COMMAND:
        return incident(folder, reviewed_workspace=True)
    if label == SERVICE_UNAVAILABLE:
        return incident(folder, reviewed_unavailable=True)
    if label == RATE_LIMIT:
        return incident(folder, reviewed_rate_limit=True)
    if label == RELAY_STOP:
        return incident(folder, reviewed_relay=True)
    if label == READ_TIMEOUT:
        return incident(folder, reviewed_timeout=True)
    return incident(
        folder,
        reviewed_simulator_refusal=label in (SIMULATOR_REFUSAL, SIMULATOR_FRAGMENT),
        reviewed_partial=label == PARTIAL_OUTPUT,
        reviewed_empty=label in (EMPTY_CLAUDE, EMPTY_GEMMA, EMPTY_SIMULATOR_MARKER),
    )


def incident(
    folder,
    *,
    reviewed_simulator_refusal=False,
    reviewed_missing_action=False,
    reviewed_partial=False,
    reviewed_empty=False,
    reviewed_timeout=False,
    reviewed_relay=False,
    reviewed_rate_limit=False,
    reviewed_unavailable=False,
    reviewed_clarification=False,
    reviewed_workspace=False,
    reviewed_seal=False,
    reviewed_early_end=False,
    reviewed_editor_refusal=False,
):
    """Compare original and restored evidence even when the worker exited nonzero."""
    folder = Path(folder)
    receipt = check_job(folder, "study")
    row = by_id(folder.name)
    require(
        row["model"] in CHECKS
        and receipt.get("worker_error") == ("BrokenPipeError" if reviewed_relay else "RuntimeError")
        and not receipt.get("grading_error"),
        "Unexpected worker error",
    )
    with (
        Ledger(folder / "copy.sqlite", read_only=True) as copy,
        Ledger(folder / "run.sqlite", read_only=True) as live,
    ):
        live.db.execute("BEGIN")
        copy.db.execute("BEGIN")
        [(aid, lane, run, number)] = targets(copy, folder.name)
        require(
            live.attempts() == copy.attempts() and (lane, run, number) == ("study", folder.name, 1),
            "Wrong attempt",
        )
        tx = copy.trace(aid)
        require(tx == live.trace(aid), "Backup mismatch")
        require(
            not copy.scores(aid) and not live.scores(aid) and receipt["score_count"] == 0,
            "Unexpected score",
        )
        audit = inspect(copy, aid)
        require(
            audit == receipt["audit"] and audit["status"] == "failure" and audit["outcome"] is None,
            "Failure did not replay",
        )
        bill = expense(copy, lane, run)
        require(
            bill == receipt["cost"]
            and (
                reviewed_timeout
                or reviewed_relay
                or reviewed_unavailable
                or reviewed_rate_limit
                or (
                    not bill["total"].get("unknown_cost")
                    and not bill["total"].get("missing_response")
                )
            ),
            "Incomplete usage",
        )
        require(
            sum(
                (
                    reviewed_simulator_refusal,
                    reviewed_missing_action,
                    reviewed_partial,
                    reviewed_empty,
                    reviewed_timeout,
                    reviewed_relay,
                    reviewed_unavailable,
                    reviewed_rate_limit,
                    reviewed_clarification,
                    reviewed_workspace,
                    reviewed_seal,
                    reviewed_early_end,
                    reviewed_editor_refusal,
                )
            )
            <= 1,
            "Ambiguous review",
        )
        if reviewed_missing_action:
            classification = verify_missing_action(tx, row)
        elif reviewed_clarification:
            classification = verify_clarification_stop(tx, row, live, copy)
        elif reviewed_editor_refusal:
            classification = verify_editor_refusal(tx, row)
        elif reviewed_early_end:
            classification = verify_workspace_stop(tx, row, early=True)
        elif reviewed_seal:
            classification = verify_seal_stop(tx, row)
        elif reviewed_workspace:
            classification = verify_workspace_stop(tx, row)
        elif reviewed_unavailable:
            classification = verify_unavailable(tx, bill["total"])
        elif reviewed_rate_limit:
            classification = verify_rate_limit(tx, bill["total"])
        elif reviewed_relay:
            classification = verify_relay_stop(tx, row, receipt)
        elif reviewed_timeout:
            classification = verify_timeout(tx, bill["total"])
        elif reviewed_empty:
            classification = verify_empty(tx, row["model"])
        elif reviewed_partial:
            classification = (
                verify_partial_gemma(tx)
                if row["model"] == "gemma"
                else verify_partial_claude(tx, row["model"])
            )
        elif reviewed_simulator_refusal:
            classification = verify_simulator_refusal(tx)
        else:
            require(
                tx[-2]["payload"].get("model") == MODELS[row["model"]]["endpoint"],
                "Unexpected model",
            )
            classification = CHECKS[row["model"]](tx)
        return dict(
            run=run,
            head=tx[-1]["hash"],
            classification=classification,
            receipt=digest(receipt),
            requests=bill["total"]["requests"],
            partial_deliveries=sum(e["kind"] == "delivery" for e in tx),
            outcome=None,
            decision="retain incomplete, never resample for this reason",
        )
