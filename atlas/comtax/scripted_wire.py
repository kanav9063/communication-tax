"""Build provider-shaped *fixtures*. No network, SDK or credentials."""

from copy import deepcopy

from .ledger import wire
from .plan import require
from .vertex import Transport, endpoint


def reply(family, value):
    records = value if isinstance(value, list) else []
    text = value if isinstance(value, str) else ""
    require(text or records, "Empty scripted response")
    if family == "maas":
        msg = dict(role="assistant", content=text or None)
        if records:
            msg["tool_calls"] = [
                dict(
                    type="function",
                    id=t["id"],
                    function=dict(name=t["name"], arguments=wire(t["arguments"]).decode()),
                )
                for t in records
            ]
        return dict(
            id="fixture",
            model="scripted",
            usage={"prompt_tokens": 16, "completion_tokens": 3},
            choices=[dict(message=msg, finish_reason="tool_calls" if records else "stop")],
        )
    if family == "claude":
        blocks = [{"type": "text", "text": text}] if text else []
        for t in records:
            blocks.append(dict(type="tool_use", id=t["id"], name=t["name"], input=t["arguments"]))
        return dict(
            id="fixture",
            model="scripted",
            role="assistant",
            content=blocks,
            usage=dict(input_tokens=16, output_tokens=3),
            stop_reason="tool_use" if records else "end_turn",
        )
    parts = [dict(text=text)] if text else []
    for t in records:
        parts.append(
            dict(
                functionCall=dict(id=t["id"], name=t["name"], args=t["arguments"]),
                thoughtSignature="fixture-only",
            )
        )
    return dict(
        responseId="fixture",
        modelVersion="scripted",
        candidates=[dict(content=dict(role="model", parts=parts), finishReason="STOP")],
        usageMetadata=dict(promptTokenCount=16, candidatesTokenCount=3, totalTokenCount=19),
    )


class Offline:
    scripted = True

    def __init__(self, replies):
        self.role = None
        self.scripts = {k: list(v) for k, v in replies.items()}

    def post(self, model, body):
        item = self.scripts[self.role].pop(0)
        if isinstance(item, BaseException):
            raise item
        return reply(endpoint(model)[0], item)


class WireScript(Transport):
    """Like fixture.Script but forces serialization and parsing through the actual transport."""

    def __init__(self, **roles):
        super().__init__(Offline(roles))
        self.seen = []

    def prepare(self, role, model, messages, tools):
        body = super().prepare(role, model, messages, tools)
        self.seen.append({"messages": deepcopy(messages), **deepcopy(body)})
        return body

    def send(self, body, role, model):
        self.connection.role = role
        return super().send(body, role, model)
