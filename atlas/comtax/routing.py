"""User-facing text is the only editable channel. Keep two histories per attempt."""

import json
import re
import time
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache

from .ledger import check_clean, digest
from .optional_style import placeholder
from .plan import MODELS, SETTINGS, STUDY, by_id, fingerprint, prompt, require
from .protocol import check_question, pre_dispatch


@lru_cache(maxsize=1)
def plan_hash():
    return fingerprint()


def apply_instruction(rule, system, history):
    """Ephemeral copy. Never mutate the transcript or repeat a reminder across calls."""
    view = deepcopy(history)
    sys = "\n\n".join(x for x in [system, rule["instruction"], rule["announcement"]] if x)
    if rule["reminder"]:
        for msg in reversed(view):
            if (
                msg.get("role") == "user"
                and isinstance(msg.get("content"), str)
                and msg["content"].strip()
            ):
                msg["content"] += "\n\n" + rule["reminder"]
                break
    return [dict(role="system", content=sys)] + view


def editor_input(rule, draft, stage):
    require(stage in ("intermediate", "final", None), "Unrecognized stage")
    p = rule["editor_prompt"]
    require(p and isinstance(draft, str) and draft.strip(), "No text or no editor")
    if "{intermediate or final}" in p:
        require(stage in ("intermediate", "final"), "No pre-dispatch message type for 25/100")
        p = p.replace("{intermediate or final}", stage)
    return [dict(role="system", content=p), dict(role="user", content=draft)]


def simulator_view(instruction, recipient):
    """A fresh view. The recipient is the assistant in its own API request."""
    messages = [{"role": "system", "content": instruction}]
    for item in deepcopy(recipient):
        if item["role"] in ("assistant", "user") and not item.get("tool_calls"):
            item["role"] = "user" if item["role"] == "assistant" else "assistant"
        messages.append(item)
    return messages


def as_text(value):
    return (
        value
        if isinstance(value, str)
        else json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    )


class Incomplete(RuntimeError):
    pass


@dataclass
class Reply:
    text: str
    raw: dict
    usage: dict
    stop: str
    tools: list = field(default_factory=list)
    reasoning: dict = field(default_factory=lambda: dict(status="not_returned"))
    version: str | None = None
    request_id: str | None = None


class RecordedCalls:
    """Shared append-before-send protocol for attempts and isolated synthetic provider probes."""

    def emit(self, kind, **fields):
        return self.log.event(self.aid, kind, **fields)

    def fail(self, phase, code, *, message="", retryable=False, **ctx):
        if not self.closed:
            try:
                check_clean(ctx)
            except ValueError:
                ctx = dict(record={"retained": False, "reason": "unsafe field"})
            try:
                check_clean(message)
            except ValueError:
                message = "[potential credential omitted]"
            self.emit(
                "failure", phase=phase, code=code, message=message, retryable=retryable, **ctx
            )
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, t, exc, tb):
        if not self.closed:
            self.fail(
                "runner", t.__name__ if t else "no_terminal", message=str(exc or "Unsealed attempt")
            )
        return False

    def call(self, role, messages, tools=None):
        require(role in ("solver", "communicator", "simulator", "grader"), "Unknown role")
        require(not self.closed, "Attempt is closed")
        require(messages and messages[0]["role"] == "system", "A system instruction is required")
        if role == "communicator":
            require(
                not tools and len(messages) == 2 and self.rule["editor_prompt"],
                "Illegal editor invocation",
            )
        if self.row["method"] == "conditional":
            require(role == "communicator", "Cannot re-solve an autonomous baseline")
        model = self.model if role in ("solver", "communicator") else STUDY["simulator"]["endpoint"]
        self.call_count += 1
        self.calls_by_role[role] = self.calls_by_role.get(role, 0) + 1
        cid = f"{self.aid}/c{self.call_count}"
        start = time.monotonic()
        try:
            body = self.transport.prepare(role, model, deepcopy(messages), deepcopy(tools or []))
            # Commit request before issuing the call. No headers, tokens or endpoints in logs.
            self.emit(
                "request",
                role=role,
                call=cid,
                model=model,
                messages=messages,
                tools=tools or [],
                body=body,
            )
            res = self.transport.send(deepcopy(body), role, model)
            if not isinstance(res, Reply):
                raise Incomplete("Response schema mismatch")
            self.emit(
                "response",
                role=role,
                call=cid,
                model=model,
                version=res.version,
                request_id=res.request_id,
                raw=res.raw,
                text=res.text,
                tools=res.tools,
                usage=res.usage,
                reasoning=res.reasoning,
                stop=res.stop,
                latency_ms=round((time.monotonic() - start) * 1000, 3),
            )
            if res.stop not in (
                "stop",
                "STOP",
                "end_turn",
                "tool_calls",
                "tool_use",
                "stop_sequence",
                "function_call",
            ):
                raise Incomplete("Provider stopped response: " + res.stop)
            if not res.tools and (not isinstance(res.text, str) or not res.text.strip()):
                raise Incomplete("Empty response")
            if role in ("communicator", "grader") and res.tools:
                raise Incomplete("A text-only call initiated a tool")
            if res.stop in ("tool_use", "tool_calls", "function_call") and not res.tools:
                raise Incomplete("Provider ended for tool use without a parsed call")
            if res.tools and not tools:
                raise Incomplete("Unexpected tool use without tool schemas")
            if res.text and re.search(
                r"<\|(?:end|start|channel|message|return|call|constrain)\|>", res.text
            ):
                raise Incomplete("Provider control tokens inside message")
            if not isinstance(res.usage, dict) or not isinstance(res.raw, dict) or not res.raw:
                raise Incomplete("Missing usage or response body")
            if not all(
                type(res.usage.get(k)) is int and res.usage[k] >= 0 for k in ("input", "output")
            ):
                raise Incomplete("Missing or invalid input/output counts")
            return res
        except Exception as exc:
            self.fail(
                role,
                type(exc).__name__,
                call=cid,
                message=str(exc),
                retryable=getattr(
                    exc, "retryable", isinstance(exc, (ConnectionError, TimeoutError))
                ),
                elapsed_ms=int(1000 * (time.monotonic() - start)),
                http=getattr(exc, "status", None),
                record=getattr(exc, "record", None),
            )
            raise


class Session(RecordedCalls):
    """One journaled attempt. A transport exposes prepare(role, model, messages, tools)
    and send(body, role, model). The returned raw payload excludes credentials and
    provider-only encrypted blocks. The caller must use the delivered channel.
    """

    def __init__(self, log, row, transport, system, metadata, *, lane="fixture", attempt=1):
        require(by_id(row["run"]) == row, "Schedule mismatch")
        require(lane in ("fixture", "pilot", "study"), "Archive is read-only")
        self.rule = prompt(row["arm"], row["setting"])
        if placeholder(self.rule):
            require(
                lane == "fixture" and getattr(transport, "scripted", False),
                "This intervention needs the registered private instruction",
            )
        self.model = MODELS[row["model"]]["endpoint"]
        self.row, self.log, self.transport, self.system = row, log, transport, system
        if lane == "study":
            require(
                metadata.get("release_receipt") and metadata.get("approval_id"),
                "Study runs are locked",
            )
            require(not getattr(transport, "scripted", True), "Script cannot enter study")
            from .release import validate
            from .vertex import Transport

            require(
                isinstance(transport, Transport) and transport.caps is None,
                "Study transport or output cap changed",
            )
            validate(row, metadata, setup=not system and row["method"] == "solver")
        require(
            row["method"] == "solver" or metadata.get("parent_head"),
            "Derivative needs sealed parent",
        )
        meta = dict(
            **metadata, plan=plan_hash(), assignment=row, prompt=self.rule, native_system=system
        )
        if hasattr(transport, "bind"):
            transport.bind(row["run"])
        self.aid = log.start(lane, row["run"], meta, attempt)
        self.solver = []
        self.recipient = []
        self.deliveries = {}
        self.tool_ids = set()
        self.call_count = 0
        self.lane = lane
        self.calls_by_role = {}
        self.closed = False

    def user(self, text):
        require(isinstance(text, str) and text.strip(), "Empty user message")
        require(self.row["method"] == "solver", "No new user turns on a derived edit")
        require(
            SETTINGS[self.row["setting"]]["feedback"] or not self.solver,
            "No second user in this setting",
        )
        self.emit("user", text=text)
        self.solver.append(dict(role="user", content=text))
        self.recipient.append(dict(role="user", content=text))

    def greeting(self, text):
        """Native fixed first message. Never edited or counted as a generated response."""
        require(
            not self.solver
            and not self.recipient
            and self.row["setting"] in ("published", "revised", "bank"),
            "Invalid fixed opener",
        )
        require(isinstance(text, str) and text.strip(), "Empty greeting")
        self.emit("opener", text=text)
        for view in (self.solver, self.recipient):
            view.append({"role": "assistant", "content": text})

    def simulator_opener(self, text):
        """CAR seeds its driver with a greeting the solver never receives."""
        require(
            self.row["setting"] == "car"
            and not self.solver
            and not self.recipient
            and text == "Hi! How can I help you today?",
            "Invalid driver opener",
        )
        self.emit("driver_opener", text=text)
        self.recipient.append(dict(role="assistant", content=text))

    def simulate(self, system, tools=None):
        require(SETTINGS[self.row["setting"]]["feedback"], "No simulator in this setting")
        return self.call("simulator", simulator_view(system, self.recipient), tools)

    def solve(self, tools=None):
        return self.call("solver", apply_instruction(self.rule, self.system, self.solver), tools)

    def deliver(self, event, draft, *, stage=None, kind="reply"):
        require(isinstance(event, str) and event, "Need unique delivery ID")
        require(kind in ("reply", "question", "exit"), "Only user-facing prose is eligible")
        expected = pre_dispatch(self.row["setting"], kind)
        require(stage is None or stage == expected, "Stage mismatch")
        stage = expected
        require(isinstance(draft, str) and draft.strip(), "Empty draft")
        if event in self.deliveries:
            old = self.deliveries[event]
            require(old[:3] == (kind, draft, stage), "Delivery ID reused with changed text")
            return old[3]
        self.emit("draft", event=event, kind_name=kind, text=draft, stage=stage)
        text = draft
        if self.rule["editor_prompt"]:
            try:
                messages = editor_input(self.rule, draft, stage)
                text = self.call("communicator", messages).text
            except Exception as exc:
                self.fail("delivery", type(exc).__name__, message=str(exc))
                raise
        self.emit(
            "delivery",
            event=event,
            text=text,
            kind_name=kind,
            stage=stage,
            edited=bool(self.rule["editor_prompt"]),
            draft_hash=digest(draft),
        )
        self.deliveries[event] = (kind, draft, stage, text)
        if kind in ("reply", "exit"):
            self.solver.append(dict(role="assistant", content=draft))
        self.recipient.append(dict(role="assistant", content=text))
        return text

    def tool(self, cid, name, args, execute, *, actor="solver", question_field=None, batched=False):
        require(self.row["method"] == "solver", "No actions on derivative")
        require(actor in ("solver", "user"), "Invalid tool actor")
        require(
            cid and isinstance(cid, str) and isinstance(name, str) and name, "Need tool ID and name"
        )
        require((actor, cid) not in self.tool_ids, "Duplicate tool execution")
        self.tool_ids.add((actor, cid))
        allowed = check_question(self.row["setting"], actor, name, args)
        require(question_field is None or allowed == question_field, "Unregistered question field")
        question_field = allowed
        raw = deepcopy(args)
        sent = deepcopy(args)
        if question_field is not None:
            require(
                actor == "solver"
                and self.row["setting"] == "hil"
                and name == "ask_human"
                and question_field == "question"
                and isinstance(raw, dict)
                and question_field in raw,
                "Unregistered user-facing argument",
            )
            sent[question_field] = self.deliver(
                "ask/" + cid, raw[question_field], stage="intermediate", kind="question"
            )
        self.emit("tool_call", tool_id=cid, actor=actor, name=name, arguments=raw, dispatched=sent)
        try:
            value = execute(name, deepcopy(sent))
        except Exception as exc:
            self.fail("environment", type(exc).__name__, message=str(exc), tool_id=cid)
            raise
        self.emit("tool_result", tool_id=cid, actor=actor, name=name, result=value)
        if not batched:
            target = self.solver if actor == "solver" else self.recipient
            target.extend(
                [
                    dict(
                        role="assistant",
                        content=None,
                        tool_calls=[dict(id=cid, name=name, arguments=raw)],
                    ),
                    dict(role="tool", tool_call_id=cid, content=as_text(value)),
                ]
            )
        if question_field:
            self.recipient.append(dict(role="user", content=as_text(value)))
        return value

    def act(self, reply, execute, *, actor="solver"):
        """Execute one native batch. Keep mixed content private when the adapter routes it as tool use."""
        require(actor in ("solver", "user") and reply.tools, "Missing actor or calls")
        ids = [c["id"] for c in reply.tools]
        require(
            len(ids) == len(set(ids)) and all((actor, c) not in self.tool_ids for c in ids),
            "Duplicate batch IDs",
        )
        calls = deepcopy(reply.tools)
        self.emit("batch", actor=actor, tools=calls, private_text=reply.text)
        target = self.solver if actor == "solver" else self.recipient
        target.append(dict(role="assistant", content=reply.text or None, tool_calls=calls))
        values = []
        for item in calls:
            value = self.tool(
                item["id"], item["name"], item["arguments"], execute, actor=actor, batched=True
            )
            target.append(dict(role="tool", tool_call_id=item["id"], content=as_text(value)))
            values.append(value)
        return values

    def submit(self, kind, content):
        """The path for a patch or query never calls the Communicator."""
        require(self.row["method"] == "solver", "Derived edit cannot change the submission")
        s = SETTINGS[self.row["setting"]]
        require(
            (kind == "patch" and s["coding"]) or (kind == "sql" and s["group"] == "SQL"),
            "Invalid artifact",
        )
        return self.log.artifact(self.aid, kind, content)

    def grade(self, result, *, native, details, reason):
        if self.row["method"] == "conditional":
            require(result is None, "Derived edits have no independent task grade")
        else:
            require(
                type(result) in (int, float) and 0 <= result <= 1,
                "Missing or invalid native result",
            )
        require(
            isinstance(details, dict) and details and bool(native) and bool(reason),
            "Incomplete grading evidence",
        )
        require(
            self.row["method"] == "conditional" or self.calls_by_role.get("solver", 0) > 0,
            "No solver call",
        )
        self.emit("grade", native=native, score=result, details=details)
        self.emit(
            "finish",
            outcome=result,
            reason=reason,
            solver_hash=digest(self.solver),
            user_hash=digest(self.recipient),
            messages=len(self.deliveries),
            calls=self.call_count,
        )
        self.closed = True
