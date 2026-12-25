"""Vertex wire formats. The default has no network access.

One transport per attempt. Conversations are isolated by role, endpoint and exact
assistant position. Signed service continuation blocks exist only in process memory
during a turn. They must never enter the trace journal, another role or a Site.
"""

import json
import re
from collections import defaultdict
from copy import deepcopy

from .ledger import check_clean, digest, wire
from .plan import MODELS, STUDY, read, require
from .routing import Incomplete, Reply

CONFIG = read("transport.json")
NAMES = {**{m["endpoint"]: k for k, m in MODELS.items()}, STUDY["simulator"]["endpoint"]: "sonnet"}
OPAQUE = {
    "signature",
    "thoughtSignature",
    "thought_signature",
    "redacted_thinking",
    "encrypted_content",
}
REASONS = (
    "returned",
    "summary",
    "not_returned",
    "unsupported",
    "disabled",
    "unavailable",
    "omitted",
)


class ProviderFailure(Incomplete):
    def __init__(self, message, status=None, record=None, *, retryable=None):
        super().__init__(message)
        self.status = status
        self.record = record
        self.retryable = (
            (status in (408, 429, 500, 502, 503, 504)) if retryable is None else retryable
        )


def visible(obj):
    """Keep the returned reasoning *text* if supplied. Opaque provider data stays in memory."""
    if isinstance(obj, dict):
        if obj.get("type") in ("redacted_thinking", "encrypted_thinking"):
            return {"type": "redacted_thinking", "withheld": True}
        if set(obj) in ({"thoughtSignature"}, {"thought_signature"}):
            return {"_service_part_withheld": True}
        return {k: visible(v) for k, v in obj.items() if k not in OPAQUE}
    if isinstance(obj, list):
        return [visible(v) for v in obj]
    return obj


def endpoint(model):
    key = NAMES[model]
    if key in CONFIG["maas"]:
        spec = CONFIG["maas"][key]
        return "maas", spec["region"], "endpoints/openapi/chat/completions"
    if key in ("haiku", "sonnet", "opus"):
        return (
            "claude",
            CONFIG["claude"]["region"],
            "publishers/anthropic/models/" + model + ":rawPredict",
        )
    require(key == "neon", "Unknown model")
    return (
        "gemini",
        CONFIG["gemini"]["region"],
        "publishers/google/models/" + model + ":generateContent",
    )


def target_url(project, model):
    require(
        re.fullmatch(r"[a-z][a-z0-9-]{4,60}[a-z0-9]|[0-9]{6,24}", project), "Invalid project name"
    )
    _, region, path = endpoint(model)
    host = ("" if region == "global" else region + "-") + "aiplatform.googleapis.com"
    return f"https://{host}/v1/projects/{project}/locations/{region}/{path}"


def body_hash(model, role, messages, tools):
    return digest([model, role, messages, tools, CONFIG])


def _num(d, k, default=None):
    n = d.get(k, default)
    require(type(n) is int and 0 <= n < 10**9, "Missing or invalid provider usage field " + k)
    return n


def usage(raw, family):
    u = raw["usageMetadata" if family == "gemini" else "usage"]
    if family == "maas":
        v = dict(
            input=_num(u, "prompt_tokens"),
            output=_num(u, "completion_tokens"),
            cache_read=_num(u.get("prompt_tokens_details") or {}, "cached_tokens", 0),
            thinking=_num(u.get("completion_tokens_details") or {}, "reasoning_tokens", 0),
        )
    elif family == "claude":
        hit = _num(u, "cache_read_input_tokens", 0)
        put = _num(u, "cache_creation_input_tokens", 0)
        v = dict(
            input=_num(u, "input_tokens") + hit + put,
            output=_num(u, "output_tokens"),
            cache_read=hit,
            cache_write=put,
        )
    else:
        thought = _num(u, "thoughtsTokenCount", 0)
        v = dict(
            input=_num(u, "promptTokenCount") + _num(u, "toolUsePromptTokenCount", 0),
            output=_num(u, "candidatesTokenCount", 0) + thought,
            thinking=thought,
            cache_read=_num(u, "cachedContentTokenCount", 0),
        )
        if "totalTokenCount" in u:
            require(
                _num(u, "totalTokenCount") == v["input"] + v["output"], "Gemini usage sum differs"
            )
    require(
        v["cache_read"] + v.get("cache_write", 0) <= v["input"]
        and v.get("thinking", 0) <= v["output"],
        "Provider usage components exceed total",
    )
    return v


def _args(v):
    if isinstance(v, str):

        def unique(pairs):
            require(len(dict(pairs)) == len(pairs), "Repeated argument name")
            return dict(pairs)

        v = json.loads(v, object_pairs_hook=unique)
    require(isinstance(v, dict), "Expected a JSON object of tool arguments")
    wire(v)  # Also rejects non-finite floats.
    return v


def _tool(call_id, name, args):
    require(all(isinstance(x, str) and x for x in (call_id, name)), "Empty function identity")
    return {"id": call_id, "name": name, "arguments": _args(args)}


def parse(raw, model, role, sequence):
    family, _, _ = endpoint(model)
    key = NAMES[model]
    tools = []
    texts = []
    thoughts = []
    continuation = None
    if family == "maas":
        require(len(raw["choices"]) == 1, "Expected one assistant response")
        choice = raw["choices"][0]
        result = choice["message"]
        require(result["role"] == "assistant", "Unexpected service role")
        stop = choice["finish_reason"]
        for c in result.get("tool_calls") or []:
            require(c.get("type", "function") == "function", "Unknown call kind")
            f = c["function"]
            tools.append(_tool(c["id"], f["name"], f["arguments"]))
        if result.get("content") is not None:
            texts.append(result["content"])
        if result.get("reasoning_content"):
            thoughts.append(result["reasoning_content"])
        require(not result.get("function_call"), "Unsupported legacy function call")
    elif family == "claude":
        require(
            raw["role"] == "assistant" and raw.get("type", "message") == "message",
            "Unexpected Claude payload",
        )
        stop = raw["stop_reason"]
        continuation = raw["content"]
        for b in continuation:
            if b["type"] == "text":
                texts.append(b["text"])
            elif b["type"] == "tool_use":
                tools.append(_tool(b["id"], b["name"], b["input"]))
            elif b["type"] == "thinking":
                if b.get("thinking"):
                    thoughts.append(b["thinking"])
            elif b["type"] != "redacted_thinking":
                raise Incomplete("Unhandled Claude message block")
    else:
        require(len(raw["candidates"]) == 1, "Expected one Gemini response")
        cand = raw["candidates"][0]
        require(cand["content"].get("role", "model") == "model", "Unexpected Gemini role")
        stop = cand["finishReason"]
        continuation = cand["content"]["parts"]
        for b in continuation:
            if b.get("thought") is True:
                if b.get("text"):
                    thoughts.append(b["text"])
            elif "functionCall" in b:
                f = b["functionCall"]
                code = f.get("id") or "local-" + str(sequence) + "-" + str(len(tools) + 1)
                tools.append(_tool(code, f["name"], f.get("args", {})))
            elif "text" in b:
                texts.append(b["text"])
            elif not (
                b.get("_service_part_withheld")
                or "thoughtSignature" in b
                or "thought_signature" in b
            ):
                raise Incomplete("Unhandled Gemini part")
    require(all(isinstance(x, str) for x in texts + thoughts), "Non-text model block")
    require(len(set(t["id"] for t in tools)) == len(tools), "Duplicate provider call ID")
    state = "not_returned"
    if thoughts:
        state = "returned" if family == "maas" else "summary"
    elif key in ("maverick", "scout"):
        state = "unsupported"
    elif key == "gemma" and role not in CONFIG["maas"]["gemma"]["thinking"]:
        state = "disabled"
    elif family == "claude" and any(b["type"] == "redacted_thinking" for b in continuation):
        state = "omitted"
    thoughts_record = dict(status=state)
    if thoughts:
        thoughts_record["blocks"] = thoughts
    res = Reply(
        text="".join(texts),
        tools=tools,
        stop=stop,
        raw=visible(raw),
        usage=usage(raw, family),
        reasoning=thoughts_record,
        version=raw.get("modelVersion") or raw.get("model"),
        request_id=raw.get("responseId") or raw.get("id"),
    )
    check_clean(res.raw)
    return res, continuation


def _cohere(history):
    """No tool responses can leak across batches. Match the declared order."""
    waiting = []
    for x in history:
        if x["role"] == "tool":
            require(waiting and waiting.pop(0) == x["tool_call_id"], "Out-of-order result")
            continue
        require(not waiting and x["role"] in ("assistant", "user"), "Unexpected history")
        if x.get("tool_calls"):
            require(x["role"] == "assistant", "Only assistant turns can call tools")
            waiting = [c["id"] for c in x["tool_calls"]]
            require(len(waiting) == len(set(waiting)), "Duplicate request IDs")
    require(not waiting, "Missing tool results")


def _blocks(family, messages, cache):
    history = messages[1:]
    _cohere(history)
    body = []
    native = {}
    for pos, m in enumerate(history, start=1):
        role = m["role"]
        tools = m.get("tool_calls") or []
        text = m.get("content") or ""
        if family == "maas":
            item = deepcopy(m)
            if tools:
                item["tool_calls"] = [
                    {
                        "type": "function",
                        "id": c["id"],
                        "function": {"name": c["name"], "arguments": wire(c["arguments"]).decode()},
                    }
                    for c in tools
                ]
            body.append(item)
            continue
        gem = family == "gemini"
        key = "parts" if gem else "content"
        if role == "tool":
            role = "user"
            cid = m["tool_call_id"]
            if gem:
                fc = native[cid]
                data = {"name": fc["name"], "response": {"output": text}}
                if fc.get("id"):
                    data["id"] = fc["id"]
                parts = [{"functionResponse": data}]
            else:
                parts = [dict(type="tool_result", tool_use_id=cid, content=text)]
        elif role == "assistant":
            role = "model" if gem else "assistant"
            if pos in cache:
                previous, parts = cache[pos]
                require(
                    previous == digest([text, tools]), "Provider continuation text or calls changed"
                )
                if gem:
                    functions = [v["functionCall"] for v in parts if "functionCall" in v]
                    require(len(functions) == len(tools), "Missing Gemini continuation")
                    native.update({c["id"]: f for c, f in zip(tools, functions)})
            else:
                require(not tools, "No service context for tool call")
                parts = [{"text": text} if gem else {"type": "text", "text": text}]
        else:
            parts = [{"text": text} if gem else {"type": "text", "text": text}]
        if body and body[-1]["role"] == role:
            body[-1][key].extend(deepcopy(parts))
        else:
            body.append({"role": role, key: deepcopy(parts)})
    return body


def payload(role, model, messages, tools, cache, cap=None):
    fam, region, path = endpoint(model)
    require(messages[0]["role"] == "system" and len(messages) > 1, "Expected system and message")
    require(role in CONFIG["roles"], "Unknown agent role")
    max_output = CONFIG["roles"][role]["output"] if cap is None else cap
    require(
        type(max_output) is int and 1 <= max_output <= CONFIG["roles"][role]["output"],
        "Bad output limit",
    )
    system = messages[0]["content"]
    body = _blocks(fam, messages, cache)
    names = [x["name"] for x in tools]
    require(len(names) == len(set(names)), "Duplicate tool definitions")
    if fam == "maas":
        opts = CONFIG["maas"][NAMES[model]]
        req = dict(
            model=opts["namespace"] + "/" + model,
            messages=[messages[0], *body],
            max_tokens=max_output,
        )
        if NAMES[model] == "gemma":
            req["chat_template_kwargs"] = {"enable_thinking": role in opts["thinking"]}
        if tools:
            req.update(
                tools=[{"type": "function", "function": t} for t in tools], tool_choice="auto"
            )
    elif fam == "claude":
        req = dict(
            anthropic_version=CONFIG["claude"]["version"], messages=body, max_tokens=max_output
        )
        if system:
            req["system"] = [{"type": "text", "text": system}]
            if len(system) >= 8192:
                req["system"][0]["cache_control"] = {"type": CONFIG["claude"]["cache"]}
        if tools:
            req["tools"] = [
                dict(
                    name=t["name"],
                    description=t.get("description", ""),
                    input_schema=t["parameters"],
                )
                for t in tools
            ]
    else:
        req = {
            "contents": body,
            "generationConfig": dict(
                maxOutputTokens=max_output,
                thinkingConfig={
                    k: CONFIG["gemini"][k] for k in ("thinkingLevel", "includeThoughts")
                },
            ),
        }
        if system:
            req["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            req["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t["name"],
                            "description": t.get("description", ""),
                            "parametersJsonSchema": t["parameters"],
                        }
                        for t in tools
                    ]
                }
            ]
    return req


class Transport:
    """A connection supplies post(model, request). No SDK defaults or silent retries."""

    def __init__(self, connection, *, cap=None):
        self.connection = connection
        self.scripted = getattr(connection, "scripted", True)
        self.pending = None
        self.caps = cap
        # A driver's JSON control envelope is never conversation history. Preserve
        # provider blocks for simulator tool turns only. Solver calls retain continuations.
        self.cache = defaultdict(dict)
        self.seq = 0
        self.bound = False

    def bind(self, assignment):
        require(not self.bound, "One transport per attempt")
        self.bound = True

    def prepare(self, role, model, messages, tools):
        require(not self.pending, "Unconsumed request")
        self.seq += 1
        family, region, path = endpoint(model)
        raw = payload(role, model, messages, tools, self.cache[(role, model)], self.caps)
        receipt = dict(
            format=CONFIG["schema"],
            model=model,
            role=role,
            provider=family,
            region=region,
            path=path,
            sequence=self.seq,
            cap=self.caps,
            source=body_hash(model, role, messages, tools),
            payload=visible(raw),
        )
        check_clean(receipt)
        self.pending = (digest(receipt), raw, len(messages))
        return receipt

    def send(self, body, role, model):
        require(
            self.pending
            and self.pending[0] == digest(body)
            and body["model"] == model
            and body["role"] == role,
            "Request changed after capture",
        )
        _, raw, position = self.pending
        self.pending = None
        response = self.connection.post(model, deepcopy(raw))
        try:
            reply, blocks = parse(response, model, role, self.seq)
            if blocks and (role == "solver" or (role == "simulator" and reply.tools)):
                self.cache[role, model][position] = (digest([reply.text, reply.tools]), blocks)
            return reply
        except Exception as e:
            # Preserve clean malformed responses so an adapter defect can be investigated.
            record = visible(response)
            try:
                check_clean(record)
                wire(record)
            except (ValueError, TypeError):
                record = {"retained": False, "reason": "unsafe payload"}
            raise ProviderFailure(
                "Invalid provider response (" + type(e).__name__ + ")", record=record
            ) from None


def verify_exchange(req, res, cache, sequence):
    """Replay serialization and decoding from the journal, without service-only signatures."""
    b = req["body"]
    model, role = req["model"], req["role"]
    family, region, path = endpoint(model)
    require(
        (b["provider"], b["region"], b["path"], b["sequence"], b["role"], b["model"])
        == (family, region, path, sequence, role, model),
        "Wire destination drift",
    )
    require(
        b["source"] == body_hash(model, role, req["messages"], req["tools"]),
        "Wire provenance mismatch",
    )
    expected = payload(role, model, req["messages"], req["tools"], cache[role, model], b["cap"])
    require(b["payload"] == expected, "Wire body differs from recorded context")
    if not res:
        return
    reply, blocks = parse(res["raw"], model, role, sequence)
    for key in ("usage", "reasoning", "tools", "text", "stop", "version", "request_id"):
        require(getattr(reply, key) == res[key], "Response differs from wire body")
    if blocks and (role == "solver" or (role == "simulator" and reply.tools)):
        cache[role, model][len(req["messages"])] = (digest([reply.text, reply.tools]), blocks)
