"""A length stop with generated tool calls is outside the no-action policy."""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import MODELS, by_id
from ops.incidents import PARTIAL_OUTPUT, verify_partial_gemma, verify_stop
from ops.intake import CHANGE, remaining


def terminal():
    meta = dict(call="test", role="solver", model=MODELS["gemma"]["endpoint"])
    req = dict(**meta, body={"provider": "maas", "payload": {"max_tokens": 30}})
    msg = dict(
        role="assistant",
        content=None,
        tool_calls=[
            dict(id="1", type="function", function=dict(name="lookup", arguments='{"index":1}'))
        ],
        reasoning_content="Test",
    )
    raw = dict(
        usage=dict(prompt_tokens=10, completion_tokens=30, total_tokens=40),
        choices=[dict(message=msg, finish_reason="length")],
    )
    res = dict(
        **meta,
        text="",
        stop="length",
        usage=dict(input=10, output=30, cache_read=0, thinking=0),
        reasoning=dict(status="returned", blocks=["Test"]),
        tools=[dict(id="1", name="lookup", arguments={"index": 1})],
        raw=raw,
    )
    failure = dict(
        call="test",
        phase="solver",
        code="Incomplete",
        message="Provider stopped response: length",
        retryable=False,
    )
    return [
        dict(kind=k, payload=v)
        for k, v in [("start", {}), ("request", req), ("response", res), ("failure", failure)]
    ]


class PartialOutputTests(TestCase):
    def test_partial_must_be_replayed_and_cannot_continue_automatically(self):
        seq = terminal()
        self.assertEqual(verify_partial_gemma(seq), PARTIAL_OUTPUT)
        with self.assertRaises(ValueError):
            verify_stop(seq)
        for k, v in (("text", "omitted"), ("tools", []), ("stop", "stop"), ("model", "other")):
            tx = deepcopy(seq)
            tx[-2]["payload"][k] = v
            with self.assertRaises(ValueError):
                verify_partial_gemma(tx)
        seq[-2]["payload"]["raw"]["usage"]["total_tokens"] = 55
        with self.assertRaises(ValueError):
            verify_partial_gemma(seq)

    def test_resumption_requires_operator_and_excludes_partial(self):
        rows = [by_id("bank.gemma." + arm + ".001.1") for arm in ("base", "plain")]
        run = rows[0]["run"]
        proof = dict(run=run, head="a" * 64, classification=PARTIAL_OUTPUT)
        decision = dict(change=digest(CHANGE), incomplete={run: digest(proof)})
        with (
            TemporaryDirectory() as tmp,
            patch("ops.incidents.incident", return_value=proof) as review,
        ):
            root = Path(tmp)
            (root / "incidents").mkdir()
            (root / "incidents" / (run + ".json")).write_text(json.dumps(proof))
            with self.assertRaises(ValueError):
                remaining(root, rows, decision)
            decision["operator_holds"] = {run: digest(proof)}
            self.assertEqual(remaining(root, rows, decision), rows[1:])
            self.assertTrue(review.call_args.kwargs["reviewed_partial"])

    def test_partial_message_with_output_limit(self):
        from ops.incidents import verify_partial_claude

        tx = terminal()
        req, resp, failure = [e["payload"] for e in tx[-3:]]
        req["model"] = resp["model"] = MODELS["haiku"]["endpoint"]
        req["body"]["provider"] = "claude"
        resp.update(
            text="Message draft",
            tools=[],
            stop="max_tokens",
            reasoning={"status": "not_returned"},
            usage=dict(input=15, output=30, cache_read=5, cache_write=0),
            raw=dict(
                content=[
                    dict(type="thinking", thinking=""),
                    dict(type="text", text="Message draft"),
                ],
                role="assistant",
                model=req["model"],
                stop_reason="max_tokens",
                usage=dict(input_tokens=10, cache_read_input_tokens=5, output_tokens=30),
            ),
        )
        failure["message"] = "Provider stopped response: max_tokens"
        self.assertEqual(verify_partial_claude(tx, "haiku"), PARTIAL_OUTPUT)
        with self.assertRaises(ValueError):
            verify_partial_claude(tx, "opus")
        resp["raw"]["usage"]["cache_read_input_tokens"] = 4
        with self.assertRaises(ValueError):
            verify_partial_claude(tx, "haiku")
        resp["raw"]["usage"]["cache_read_input_tokens"] = 5
        resp["text"] = "Changed"
        with self.assertRaises(ValueError):
            verify_partial_claude(tx, "haiku")

    @staticmethod
    def _empty_simulator_tool_stop():
        from comtax.plan import STUDY

        tx = terminal()
        req, resp, err = [e["payload"] for e in tx[-3:]]
        req["model"] = resp["model"] = STUDY["simulator"]["endpoint"]
        req["role"] = resp["role"] = err["phase"] = "simulator"
        req["body"]["provider"] = "claude"
        resp.update(
            text="",
            tools=[],
            stop="tool_use",
            reasoning={"status": "not_returned"},
            usage=dict(input=100, output=24, cache_read=0, cache_write=0),
            raw=dict(
                content=[],
                role="assistant",
                model=req["model"],
                stop_reason="tool_use",
                usage=dict(input_tokens=100, output_tokens=24),
            ),
        )
        err["message"] = "Empty response"
        return tx

    def test_empty_marker_requires_tool_enabled_simulator(self):
        from ops.incidents import EMPTY_SIMULATOR_MARKER, verify_empty

        tx = self._empty_simulator_tool_stop()
        req, resp = (e["payload"] for e in tx[-3:-1])
        req["tools"] = [{"name": "check_setting"}]
        marker = {"type": "thinking", "thinking": ""}
        resp["raw"].update(type="message", content=[marker])
        for solver in ("haiku", "gemma"):
            self.assertEqual(verify_empty(tx, solver), EMPTY_SIMULATOR_MARKER)
        for key, value in (
            ("role", "user"),
            ("stop_reason", "end_turn"),
            ("stop_details", {"reason": "blocked"}),
            ("tool_calls", [{"name": "check_setting"}]),
            ("content", [dict(marker, thinking="present")]),
            ("content", [marker, marker]),
            ("content", [marker, {"type": "text", "text": "an answer"}]),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                bad = deepcopy(tx)
                bad[-2]["payload"]["raw"][key] = value
                verify_empty(bad, "gemma")
        req["tools"] = []
        with self.assertRaises(ValueError):
            verify_empty(tx, "gemma")

    def test_empty_simulator_tool_use_is_not_an_action(self):
        from ops.incidents import EMPTY_CLAUDE, verify_empty

        tx = self._empty_simulator_tool_stop()
        for solver in ("haiku", "gemma"):
            self.assertEqual(verify_empty(tx, solver), EMPTY_CLAUDE)
        # The simulator validation cannot be borrowed by a solver or by a
        # record whose failure belongs to another actor.
        for role in ("solver", "communicator"):
            bad = deepcopy(tx)
            bad[-1]["payload"]["phase"] = role
            with self.assertRaises(ValueError):
                verify_empty(bad, "gemma")
            bad[-2]["payload"]["role"] = bad[-3]["payload"]["role"] = role
            with self.assertRaises(ValueError):
                verify_empty(bad, "gemma")
        for key, value in (
            ("model", "wrong"),
            ("content", [{"type": "text", "text": "omitted"}]),
            ("stop_reason", "refusal"),
            ("usage", dict(input_tokens=30, output_tokens=24)),
        ):
            bad = deepcopy(tx)
            bad[-2]["payload"]["raw"][key] = value
            with self.assertRaises(ValueError):
                verify_empty(bad, "haiku")
            with self.assertRaises(ValueError):
                verify_empty(bad, "gemma")
