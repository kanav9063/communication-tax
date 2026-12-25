import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import by_id
from ops.incidents import REASONING_ONLY, verify_stop
from ops.intake import CHANGE, remaining
from ops.packets import safe_labels


def sequence():
    msg = dict(content=None, tool_calls=None, reasoning_content="Example", role="assistant")
    req = dict(call="r", role="solver", model="test")
    res = dict(
        **req,
        stop="stop",
        text="",
        tools=[],
        reasoning=dict(status="returned", blocks=["Example"]),
        raw=dict(choices=[dict(message=msg, finish_reason="stop")]),
    )
    failure = dict(
        call="r",
        phase="solver",
        message="Empty response",
        code="Incomplete",
        http=None,
        retryable=False,
    )
    return [
        dict(kind=k, payload=p)
        for k, p in [("start", {}), ("request", req), ("response", res), ("failure", failure)]
    ]


class IncidentTests(TestCase):
    def test_must_be_verified_against_the_raw_record(self):
        tx = sequence()
        self.assertEqual(verify_stop(tx), REASONING_ONLY)
        for key, value in (
            ("content", "parser lost visible text"),
            ("tool_calls", ["lookup"]),
            ("reasoning_content", ""),
            ("refusal", "stop"),
        ):
            copy = deepcopy(tx)
            copy[2]["payload"]["raw"]["choices"][0]["message"][key] = value
            with self.assertRaises(ValueError):
                verify_stop(copy)
        for pos, key, value in [
            (1, "call", "different"),
            (2, "tools", [1]),
            (3, "http", 429),
            (3, "phase", "simulator"),
            (2, "stop", "length"),
        ]:
            copy = deepcopy(tx)
            copy[pos]["payload"][key] = value
            with self.assertRaises(ValueError):
                verify_stop(copy)

    def test_empty_gemma_terminal_needs_separate_review(self):
        from comtax.plan import MODELS
        from ops.incidents import EMPTY_GEMMA

        events = sequence()
        req, reply, _ = [e["payload"] for e in events[-3:]]
        req["model"] = reply["model"] = MODELS["gemma"]["endpoint"]
        req["body"] = {"provider": "maas"}
        reply.update(
            reasoning=dict(status="not_returned"), usage=dict(output=1, input=42, thinking=0)
        )
        raw = reply["raw"]
        raw["usage"] = dict(completion_tokens=1, prompt_tokens=42, total_tokens=43)
        choice = raw["choices"][0]
        choice["index"] = 0
        choice["message"]["reasoning_content"] = None
        with self.assertRaises(ValueError):
            verify_stop(events)
        self.assertEqual(verify_stop(events, reviewed_empty=True), EMPTY_GEMMA)
        for key, val in (
            ("content", "answer"),
            ("reasoning_content", "returned"),
            ("refusal", "refused"),
            ("tool_calls", [{}]),
        ):
            bad = deepcopy(events)
            bad[2]["payload"]["raw"]["choices"][0]["message"][key] = val
            with self.assertRaises(ValueError):
                verify_stop(bad, reviewed_empty=True)
        raw["usage"]["total_tokens"] += 1
        with self.assertRaises(ValueError):
            verify_stop(events, reviewed_empty=True)

    def test_length_requires_matching_budget(self):
        from ops.incidents import TOKEN_LIMIT

        tx = sequence()
        tx[1]["payload"]["body"] = {"payload": {"max_tokens": 8192}}
        reply = tx[2]["payload"]
        reply["usage"] = {"output": 8192}
        reply["raw"]["usage"] = {"completion_tokens": 8192}
        reply["raw"]["choices"][0]["finish_reason"] = "length"
        reply["stop"] = "length"
        tx[3]["payload"]["message"] = "Provider stopped response: length"
        self.assertEqual(verify_stop(tx), TOKEN_LIMIT)
        reply["usage"]["output"] = 7000
        with self.assertRaises(ValueError):
            verify_stop(tx)

    def test_resume_keeps_ungraded_attempt(self):
        rows = [by_id("published.gemma." + k + ".001.1") for k in ("base", "plain")]
        run = rows[0]["run"]
        proof = dict(run=run, head="a" * 64)
        decision = dict(change=digest(CHANGE), incomplete={run: digest(proof)})
        with TemporaryDirectory() as tmp, patch("ops.incidents.incident", return_value=proof):
            root = Path(tmp)
            (root / "incidents").mkdir()
            path = root / "incidents" / (run + ".json")
            path.write_text(json.dumps(proof))
            self.assertEqual(remaining(root, rows, decision), rows[1:])
            path.write_text("{}")
            with self.assertRaises(ValueError):
                remaining(root, rows, decision)
            with self.assertRaises(ValueError):
                remaining(root, rows[1:], decision)

    def test_bad_model_identifier_kept_out_of_projection(self):
        v = dict(
            events=[dict(kind=k, tool="invalid<text") for k in ("tool_call", "tool_result")]
            + [dict(tool="valid")]
        )
        copy = safe_labels(deepcopy(v))["events"]
        self.assertEqual(copy[0]["tool"], copy[1]["tool"])
        self.assertTrue(copy[0]["tool"].startswith("malformed-tool/"))
        self.assertNotIn("<text", repr(copy))
        self.assertEqual(copy[2]["tool"], "valid")


class ThinkingBudgetTests(TestCase):
    @staticmethod
    def history():
        req = dict(
            role="communicator",
            model="gemini-4-neon",
            call="c",
            body={"provider": "gemini", "payload": {"generationConfig": {"maxOutputTokens": 20}}},
        )
        response = dict(
            role=req["role"],
            model=req["model"],
            call="c",
            stop="MAX_TOKENS",
            text="",
            tools=[],
            reasoning=dict(status="summary", blocks=["Example"]),
            usage=dict(input=7, output=20, thinking=20),
            raw=dict(
                usageMetadata=dict(promptTokenCount=7, totalTokenCount=27, thoughtsTokenCount=20),
                candidates=[
                    dict(
                        content=dict(parts=[dict(text="Example", thought=True)]),
                        finishReason="MAX_TOKENS",
                    )
                ],
            ),
        )
        error = dict(
            code="Incomplete",
            message="Provider stopped response: MAX_TOKENS",
            retryable=False,
            http=None,
            phase="communicator",
            call="c",
        )
        return [
            dict(kind=k, payload=p)
            for k, p in [
                ("start", {}),
                ("request", req),
                ("response", response),
                ("failure", error),
            ]
        ]

    def test_max_tokens(self):
        from ops.incidents import THINKING_LIMIT, verify_thinking_limit

        s = self.history()
        self.assertEqual(verify_thinking_limit(s), THINKING_LIMIT)
        for key, x in (
            ("role", "different"),
            ("stop", "OTHER"),
            ("text", "Visible"),
            ("tools", ["Tool"]),
        ):
            seq = deepcopy(s)
            seq[-2]["payload"][key] = x
            with self.assertRaises(ValueError):
                verify_thinking_limit(seq)
        s[-2]["payload"]["raw"]["candidates"][0]["content"]["parts"][0]["thought"] = False
        with self.assertRaises(ValueError):
            verify_thinking_limit(s)
        s = self.history()
        s[-2]["payload"]["raw"]["usageMetadata"]["thoughtsTokenCount"] = 19
        with self.assertRaises(ValueError):
            verify_thinking_limit(s)


class ProviderLimitTests(TestCase):
    def test_no_claim_about_unavailable_reasoning(self):
        from ops.incidents import CLAUDE_LIMIT, verify_claude_limit

        events = sequence()
        q, r, f = [e["payload"] for e in events[-3:]]
        q.update(body=dict(provider="claude", payload=dict(max_tokens=4096)))
        r.update(
            raw=dict(
                model=q["model"],
                role="assistant",
                content=[{"type": "thinking", "thinking": ""}],
                usage={"output_tokens": 4096},
                stop_reason="max_tokens",
            ),
            reasoning={"status": "not_returned"},
            stop="max_tokens",
            usage=dict(output=4096),
        )
        f["message"] = "Provider stopped response: max_tokens"
        self.assertEqual(verify_claude_limit(events), CLAUDE_LIMIT)
        from ops.incidents import CLAUDE_EMPTY

        empty = deepcopy(events)
        _, er, ef = [e["payload"] for e in empty[-3:]]
        er["raw"]["stop_reason"] = er["stop"] = "end_turn"
        ef["message"] = "Empty response"
        er["usage"]["output"] = er["raw"]["usage"]["output_tokens"] = 694
        self.assertEqual(verify_claude_limit(empty), CLAUDE_EMPTY)
        er["raw"]["stop_details"] = {"type": "refusal"}
        with self.assertRaises(ValueError):
            verify_claude_limit(empty)
        er["raw"]["stop_details"] = None
        er["raw"]["content"][0]["thinking"] = "Non-empty"
        with self.assertRaises(ValueError):
            verify_claude_limit(empty)
        r["raw"]["content"].append({"type": "text", "text": "Reply"})
        with self.assertRaises(ValueError):
            verify_claude_limit(events)
        r["raw"]["content"].pop()
        r["usage"]["output"] = 4095
        with self.assertRaises(ValueError):
            verify_claude_limit(events)
