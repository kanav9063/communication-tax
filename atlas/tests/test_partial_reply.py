"""A length stop with generated tool calls is outside the no-action policy."""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import MODELS, by_id
from ops.incidents import GEMMA_PARTIAL, verify_partial_gemma, verify_stop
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
        self.assertEqual(verify_partial_gemma(seq), GEMMA_PARTIAL)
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
        proof = dict(run=run, head="a" * 64, classification=GEMMA_PARTIAL)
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
