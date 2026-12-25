"""Synthetic wire examples only. No provider, wallet or HTTP access."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.analysis import attach_metrics
from comtax.audit import inspect
from comtax.fixture import DRAFT, EDIT, SYSTEM, row_for, schema
from comtax.forecast import cost
from comtax.ledger import Ledger, wire
from comtax.plan import MODELS, STUDY
from comtax.routing import Session
from comtax.site import packets, public_events, sample
from comtax.vertex import NAMES, ProviderFailure, Transport, endpoint, parse, target_url


class Transcript:
    scripted = True

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, model, body):
        self.calls.append((model, body))
        ans = self.responses.pop(0)
        if isinstance(ans, Exception):
            raise ans
        return ans


def make(family, text=None, tools=(), thought=False, twice=False):
    thought_text = "synthetic-analysis"
    if family == "claude":
        blocks = (
            [dict(type="thinking", thinking=thought_text, signature="ephemeral-value")]
            if thought
            else []
        )
        if text is not None:
            blocks.append(dict(type="text", text=text))
        for i, name in enumerate(tools):
            blocks.append(dict(type="tool_use", id="t" + str(i), name=name, input={"index": i}))
        return dict(
            id="mock",
            role="assistant",
            content=blocks,
            stop_reason="tool_use" if tools else "end_turn",
            usage=dict(
                input_tokens=80,
                cache_creation_input_tokens=15,
                cache_read_input_tokens=5,
                output_tokens=8,
            ),
            model="anthropic-v1",
        )
    if family == "gemini":
        parts = (
            [dict(thought=True, text=thought_text, thoughtSignature="ephemeral-value")]
            if thought
            else []
        )
        if text is not None:
            parts.append(dict(text=text))
        for i, name in enumerate(tools):
            parts.append(
                {
                    "functionCall": {"name": name, "args": {"index": i}, "id": "n" + str(i)},
                    "thoughtSignature": "ephemeral-value",
                }
            )
        return {
            "responseId": "mock",
            "modelVersion": "gemini-test",
            "candidates": [{"content": {"parts": parts, "role": "model"}, "finishReason": "STOP"}],
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": 8,
                "totalTokenCount": 11 + 100,
                "thoughtsTokenCount": 3,
            },
        }
    msg = {
        "role": "assistant",
        "content": text,
        "tool_calls": [
            {
                "type": "function",
                "function": {"name": name, "arguments": json.dumps({"index": i})},
                "id": "t" + str(i),
            }
            for i, name in enumerate(tools)
        ],
    }
    if thought:
        msg["reasoning_content"] = thought_text
    return dict(
        id="mock",
        model="google/test",
        usage=dict(prompt_tokens=100, completion_tokens=8),
        choices=[dict(message=msg, finish_reason="tool_calls" if tools else "stop")],
    )


class Vertex(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Ledger(Path(tmp.name) / "test.sqlite")
        self.addCleanup(self.log.db.close)

    def test_car_driver_envelope_never_becomes_conversation(self):
        envelope = json.dumps(
            dict(
                user_message="Set the temperature.",
                conversation_control_keyword="CONTINUE",
                reasoning_if_continue_or_stop="private driver state",
            )
        )
        tr = Transport(
            Transcript(
                make("claude", envelope),
                make("maas", DRAFT),
                make("maas", EDIT),
                make("claude", envelope),
            )
        )
        with Session(self.log, row_for("car.gemma.cap10-silent"), tr, SYSTEM, {}) as s:
            s.simulator_opener("Hi! How can I help you today?")

            def turn():
                msg = s.simulate("You are the driver.")
                view = json.loads(msg.text)
                s.emit(
                    "native",
                    operation="driver",
                    control=view["conversation_control_keyword"],
                    delivery=view["user_message"],
                )
                s.user(view["user_message"])

            turn()
            s.deliver("m", s.solve([]).text)
            turn()
            s.grade(0, native="synthetic", details={"check": "car"}, reason="stop")
        self.assertNotIn(b"private driver state", wire(tr.connection.calls[-1]))
        self.assertIn(EDIT.encode(), wire(tr.connection.calls[-1]))
        self.assertEqual(inspect(self.log, s.aid)["status"], "complete")

    def test_destinations(self):
        for m in NAMES:
            url = target_url("test-project", m)
            family, region, path = endpoint(m)
            self.assertTrue(url.endswith(region + "/" + path))
            self.assertIn("aiplatform.googleapis.com/v1", url)
            if m.startswith("llama-"):
                self.assertEqual(region, "us-east5")
        with self.assertRaises(ValueError):
            target_url("../bad", STUDY["simulator"]["endpoint"])

    def test_all_six_wire_histories(self):
        for m, info in MODELS.items():
            with self.subTest(model=m):
                key = info["endpoint"]
                fam = endpoint(key)[0]
                mock = Transcript(
                    make(fam, "checking", tools=["get_a", "get_b"], thought=True),
                    make(fam, DRAFT),
                    make(fam, EDIT),
                    make("claude", "That worked."),
                    make(fam, "Ok."),
                    make(fam, "Done."),
                )
                tr = Transport(mock)
                row = row_for("published." + m + ".cap10-silent")
                with Session(self.log, row, tr, SYSTEM, {}) as s:
                    s.user("Hi!")
                    tools = [schema("get_a"), schema("get_b")]
                    first = s.solve(tools)
                    self.assertEqual(len(first.tools), 2)
                    self.assertTrue(first.reasoning["blocks"])
                    s.act(first, lambda n, q: "item" + str(q["index"]))
                    sec = s.solve(tools)
                    s.deliver("d", sec.text)
                    ans = s.simulate("Act as a customer.")
                    s.user(ans.text)
                    other = s.solve(tools)
                    s.deliver("e", other.text)
                    s.grade(1, native="synthetic", details={"case": "recorded"}, reason="done")
                    self.assertNotEqual(s.solver, s.recipient)
                verdict = inspect(self.log, s.aid)
                self.assertEqual(verdict["status"], "complete", verdict)
                self.assertEqual(verdict["communication"]["words"], 11)
                self.assertEqual(verdict["tools"], 2)
                self.assertEqual(verdict["calls"], {"communicator": 2, "solver": 3, "simulator": 1})
                record = wire(self.log.trace(s.aid))
                self.assertNotIn(b"ephemeral-value", record)
                self.assertIn(b"synthetic-analysis", record)
                self.assertIn(EDIT.encode(), wire(mock.calls[3]))
                self.assertNotIn(DRAFT.encode(), wire(mock.calls[3]))
                self.assertIn(DRAFT.encode(), wire(mock.calls[4]))
                self.assertNotIn(EDIT.encode(), wire(mock.calls[4]))
                self.assertNotIn(b"checking", wire(mock.calls[2]))
                self.assertNotIn(b"synthetic-analysis", wire(mock.calls[2]))
                self.assertNotIn(b"get_a", wire(mock.calls[3]))
                if fam != "maas":
                    self.assertIn(b"ephemeral-value", wire(mock.calls[1]))
                if fam == "gemini":
                    g = mock.calls[1][1]["contents"]
                    self.assertEqual(
                        [v["functionResponse"]["id"] for v in g[2]["parts"]], ["n0", "n1"]
                    )
                if m == "gemma":
                    self.assertTrue(mock.calls[0][1]["chat_template_kwargs"]["enable_thinking"])
                    self.assertFalse(mock.calls[2][1]["chat_template_kwargs"]["enable_thinking"])
                if fam == "claude":
                    self.assertEqual(first.usage["input"], 100)
                    self.assertNotIn("temperature", mock.calls[0][1])
                with self.assertRaises(ValueError):
                    Session(self.log, row, tr, SYSTEM, {})

    def test_claude_opaque(self):
        x = make("claude", "ok")
        x["content"].insert(0, {"type": "redacted_thinking", "data": "do-not-keep"})
        y, ctx = parse(x, MODELS["haiku"]["endpoint"], "solver", 1)
        self.assertEqual(y.reasoning, {"status": "omitted"})
        self.assertNotIn("do-not-keep", str(y.raw))
        self.assertIn("do-not-keep", str(ctx))

    def test_malformed_payload(self):
        row = row_for("published.gemma.base")
        for i, key in enumerate(("content", "arguments", "usage", "duplicate", "unsafe")):
            x = make("maas", "foo", tools=["search", "find"])
            msg = x["choices"][0]["message"]
            if key == "content":
                msg["content"] = []
            if key == "arguments":
                msg["tool_calls"][0]["function"]["arguments"] = '{"item":2,"item":1}'
            if key == "usage":
                x["usage"] = {}
            if key == "duplicate":
                msg["tool_calls"][1]["id"] = "t0"
            if key == "unsafe":
                x["headers"] = {"dummy": "excluded"}
            with self.assertRaises(ProviderFailure):
                with Session(
                    self.log,
                    row,
                    Transport(Transcript(x)),
                    SYSTEM,
                    {"retry_review": "manual", "retry_reason": "wire test"},
                    attempt=i + 1,
                ) as s:
                    s.user("Hi")
                    s.solve([schema("search"), schema("find")])
            err = self.log.trace(s.aid)[-1]["payload"]
            self.assertEqual(inspect(self.log, s.aid)["status"], "failure")
            if key == "unsafe":
                self.assertNotIn("excluded", str(err))
            else:
                self.assertEqual(err["record"], x)

    def test_unlogged_drift(self):
        class Drift(Transport):
            def prepare(self, *args):
                v = super().prepare(*args)
                v["payload"]["messages"][1]["content"] = "wrong recipient"
                return v

        connection = Transcript(make("maas", "ok"))
        with self.assertRaises(ValueError):
            with Session(
                self.log, row_for("published.gemma.base"), Drift(connection), SYSTEM, {}
            ) as s:
                s.user("Hi")
                s.solve()
        self.assertEqual(len(connection.calls), 0)
        self.assertEqual(inspect(self.log, s.aid)["status"], "quarantined")

    def test_failure_and_cost(self):
        m = row_for("published.opus.base")
        ex = ProviderFailure("Rate limit", 429, {"code": "THROTTLED"})
        with self.assertRaises(ProviderFailure):
            with Session(self.log, m, Transport(Transcript(ex)), SYSTEM, {}) as s:
                s.user("test")
                s.solve()
        e = self.log.trace(s.aid)[-1]["payload"]
        self.assertTrue(e["retryable"])
        self.assertEqual(e["http"], 429)
        self.assertAlmostEqual(cost("haiku", dict(input=100000, output=0)), 0.01)
        self.assertAlmostEqual(cost("haiku", dict(input=100001, output=0)), 0.0500005)
        self.assertAlmostEqual(
            cost("sonnet", dict(input=100, output=8, cache_read=5, cache_write=15)), 0.000278
        )
        with self.assertRaises(ValueError):
            cost("scout", dict(input=20, output=1, cache_read=2))

    def test_long_unicode_previews(self):
        question = 'लेख "📲"\n' * 550
        tx = [dict(kind="user", seq=0, payload={"text": "Hi"})]
        for i in range(1, 151):
            if i % 2:
                tx.append(dict(kind="delivery", seq=i, payload={"edited": True, "text": question}))
            else:
                tx.append(
                    dict(
                        kind="tool_result",
                        seq=i,
                        payload={"actor": "solver", "name": "ask_human", "result": question},
                    )
                )
        result = public_events(tx, True)
        self.assertEqual(len(result), 151)
        self.assertTrue(len(wire(result)) <= 600_000)
        self.assertFalse(result[0]["cut"])
        self.assertEqual(result[0]["text"], "Hi")
        for row in result[1:]:
            prefix = "answer_" if "answer" in row else ""
            self.assertEqual(row[prefix + "words"], len(question.split()))
            kept = row["answer" if prefix else "text"]
            self.assertTrue(row[prefix + "cut"])
            self.assertTrue(kept and len(kept) < 2400 and question.startswith(kept))
        self.assertEqual(result, public_events(tx, True))
        self.assertNotIn("📲".encode(), wire(public_events(tx)))
        self.assertEqual(tx[1]["payload"]["text"], question)

    def test_projection(self):
        v = Transcript(make("maas", "No names here", thought=True))
        with Session(
            self.log, row_for("published.gemma.base"), Transport(v), SYSTEM, {}, lane="pilot"
        ) as s:
            s.user("Can you check?")
            reply = s.solve()
            s.deliver("a", reply.text)
            s.grade(1, native="synthetic", details={"sample": True}, reason="test")
        attach_metrics(self.log, s.aid)
        v = list(packets(self.log, "pilot"))
        self.assertEqual(len(v), 1)
        self.assertEqual(len(v[0]["rows"][0]["scores"]), 3)
        self.assertNotIn(b"synthetic-analysis", wire(v))
        self.assertNotIn(b"No names here", wire(v))
        self.assertIn("No names here", wire(sample(self.log, s.aid, True)).decode())
        self.assertEqual(list(packets(self.log, "study")), [])
