"""Review a billed answer that signaled tool use but supplied no action."""

from comtax.plan import MODELS, require
from comtax.vertex import parse

MISSING_ACTION = "provider-tool-stop-with-empty-list/1"


def verify_missing_action(events, row):
    """Preserve text as evidence. Never treat it as a command or a delivery."""
    require(
        row["model"] in ("gemma", "haiku", "opus")
        and row["method"] == "solver"
        and len(events) >= 4
        and [e["kind"] for e in events[-3:]] == ["request", "response", "failure"],
        "Wrong termination sequence",
    )
    request, reply, failure = [e["payload"] for e in events[-3:]]
    require(
        request["call"] == reply["call"] == failure["call"]
        and request["role"] == reply["role"] == failure["phase"] == "solver"
        and request["model"] == reply["model"] == MODELS[row["model"]]["endpoint"]
        and request["tools"]
        and failure["message"] == "Provider ended for tool use without a parsed call"
        and failure["code"] == "Incomplete"
        and failure.get("http") is None
        and failure["retryable"] is False,
        "Unexpected terminal call",
    )
    raw = reply["raw"]
    if row["model"] == "gemma":
        require(request["body"]["provider"] == "maas", "Unexpected Gemma route")
        _verify_gemma(request, reply, raw)
    else:
        _verify_claude(request, reply, raw)
    replay, _ = parse(raw, request["model"], "solver", 0)
    require(
        all(
            reply[key] == getattr(replay, key)
            for key in ("text", "tools", "stop", "reasoning", "usage")
        ),
        "Wire response mismatch",
    )
    return MISSING_ACTION


def _verify_claude(request, reply, raw):
    """The wire says tool_use, yet all blocks contain only text or thinking."""
    blocks = raw.get("content")
    limit = request["body"]["payload"]["max_tokens"]
    require(
        request["body"]["provider"] == "claude"
        and raw["model"] == request["model"]
        and raw["role"] == "assistant"
        and raw["type"] == "message"
        and raw["stop_reason"] == reply["stop"] == "tool_use"
        and raw.get("stop_details") is None
        and raw.get("stop_sequence") is None
        and not any(raw.get(k) for k in ("tool_calls", "function_call", "refusal"))
        and isinstance(blocks, list)
        and all(
            b.get("type") in ("text", "thinking") and set(b) == {"type", b["type"]} for b in blocks
        )
        and reply["text"].strip()
        and reply["tools"] == []
        and type(limit) is int
        and 0 < reply["usage"]["output"] < limit
        and reply["usage"]["input"] > 0,
        "Not a text-only Claude tool stop",
    )


def _verify_gemma(request, reply, raw):
    require(len(raw["choices"]) == 1, "Ambiguous provider reply")
    choice = raw["choices"][0]
    msg = choice["message"]
    require(
        choice["finish_reason"] == reply["stop"] == "tool_calls"
        and msg["role"] == "assistant"
        and msg.get("tool_calls") == reply["tools"] == []
        and not msg.get("function_call")
        and not msg.get("refusal")
        and isinstance(msg.get("content"), str)
        and msg["content"].strip(),
        "Different action state",
    )
    usage = raw["usage"]
    limit = request["body"]["payload"]["max_tokens"]
    require(
        type(limit) is int
        and 0 < usage["completion_tokens"] < limit
        and usage["prompt_tokens"] > 0
        and usage["total_tokens"] == usage["completion_tokens"] + usage["prompt_tokens"],
        "Missing or ambiguous usage",
    )
