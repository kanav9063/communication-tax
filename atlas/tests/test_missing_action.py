import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import MODELS, by_id
from ops.incidents import verify_stop
from ops.intake import CHANGE, remaining
from ops.missing_action import MISSING_ACTION, verify_missing_action


def example():
    details = dict(call="test", role="solver", model=MODELS["gemma"]["endpoint"])
    message = dict(
        content="unfinished text", role="assistant", tool_calls=[], reasoning_content="test"
    )
    raw = dict(
        usage=dict(prompt_tokens=11, completion_tokens=14, total_tokens=25),
        choices=[dict(finish_reason="tool_calls", message=message)],
    )
    return [
        dict(kind="start", payload={}),
        dict(
            kind="request",
            payload=dict(
                **details,
                body=dict(provider="maas", payload=dict(max_tokens=100)),
                tools=[{"name": "get"}],
            ),
        ),
        dict(
            kind="response",
            payload=dict(
                **details,
                raw=raw,
                tools=[],
                stop="tool_calls",
                text="unfinished text",
                reasoning=dict(status="returned", blocks=["test"]),
                usage=dict(input=11, output=14, cache_read=0, thinking=0),
            ),
        ),
        dict(
            kind="failure",
            payload=dict(
                call="test",
                phase="solver",
                code="Incomplete",
                message="Provider ended for tool use without a parsed call",
                retryable=False,
            ),
        ),
    ]


class MissingActionTests(TestCase):
    def setUp(self):
        self.row = by_id("bank.gemma.base.001.1")

    def test_tool_use_stop_with_only_claude_text(self):
        row = by_id("published.opus.base.001.1")
        tx = example()
        req, res, _ = (e["payload"] for e in tx[-3:])
        req["model"] = res["model"] = MODELS["opus"]["endpoint"]
        req["body"]["provider"] = "claude"
        res.update(
            raw=dict(
                model=req["model"],
                role="assistant",
                type="message",
                stop_reason="tool_use",
                content=[dict(type="thinking", thinking=""), dict(type="text", text=res["text"])],
                usage=dict(input_tokens=7, cache_read_input_tokens=4, output_tokens=14),
            ),
            reasoning=dict(status="not_returned"),
            stop="tool_use",
            usage=dict(input=11, output=14, cache_read=4, cache_write=0),
        )
        self.assertEqual(verify_missing_action(tx, row), MISSING_ACTION)
        for field, value in (
            ("content", []),
            ("content", [dict(type="text", text="different")]),
            ("content", [dict(type="tool_use", id="1", name="get", input={})]),
            ("content", [dict(type="text", text=res["text"], input={})]),
            ("stop_details", {"refusal": True}),
            ("stop_reason", "max_tokens"),
            ("model", "wrong"),
            ("usage", dict(input_tokens=11, output_tokens=14)),
        ):
            bad = deepcopy(tx)
            bad[-2]["payload"]["raw"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_missing_action(bad, row)
        bad = deepcopy(tx)
        bad[-3]["payload"]["role"] = "simulator"
        with self.assertRaises(ValueError):
            verify_missing_action(bad, row)
        with self.assertRaises(ValueError):
            verify_missing_action(tx, self.row)

    def test_explicit_review_required(self):
        tx = example()
        self.assertEqual(verify_missing_action(tx, self.row), MISSING_ACTION)
        with self.assertRaises(ValueError):
            verify_stop(tx)
        with self.assertRaises(ValueError):
            verify_stop(tx, reviewed_empty=True)

    def test_reject_other_stops_and_inconsistent_evidence(self):
        for path, value in [
            (("text",), "new"),
            (("call",), "other"),
            (("tools",), [{}]),
            (("role",), "simulator"),
            (("raw", "choices", 0, "message", "tool_calls"), [{}]),
            (("raw", "choices", 0, "message", "tool_calls"), None),
            (("raw", "choices", 0, "message", "refusal"), "decline"),
            (("raw", "choices", 0, "message", "function_call"), {"name": "get"}),
            (("raw", "choices", 0, "finish_reason"), "length"),
            (("raw", "usage", "total_tokens"), 5),
            (("usage", "output"), 15),
        ]:
            tx = deepcopy(example())
            node = tx[-2]["payload"]
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                verify_missing_action(tx, self.row)
        tx = example()
        tx.insert(-1, dict(kind="tool_call", payload={}))
        with self.assertRaises(ValueError):
            verify_missing_action(tx, self.row)

    def test_incident_digest_is_required_and_affected_id_never_returns(self):
        rows = [self.row, by_id("bank.gemma.plain.001.1")]
        run = self.row["run"]
        evidence = dict(run=run, head="a" * 64, classification=MISSING_ACTION)
        decision = dict(change=digest(CHANGE), incomplete={run: digest(evidence)})
        with (
            TemporaryDirectory() as folder,
            patch("ops.incidents.incident", return_value=evidence) as check,
        ):
            root = Path(folder)
            (root / "incidents").mkdir()
            (root / "incidents" / (run + ".json")).write_text(json.dumps(evidence))
            for holds in ({}, {run: "b" * 64}):
                decision["operator_holds"] = holds
                with self.assertRaises(ValueError):
                    remaining(root, rows, decision)
            decision["operator_holds"] = {run: digest(evidence)}
            self.assertEqual(remaining(root, rows, decision), rows[1:])
            self.assertTrue(check.call_args.kwargs["reviewed_missing_action"])
