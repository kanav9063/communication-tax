"""A simulator refusal is retained. It is never accepted by the no-action policy."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import STUDY, by_id
from comtax.site import private_write
from ops.incidents import SIMULATOR_REFUSAL, verify_simulator_refusal
from ops.intake import CHANGE, remaining


class SimulatorStopTest(unittest.TestCase):
    def history(self):
        role = dict(role="simulator", model=STUDY["simulator"]["endpoint"], call="a")
        raw = dict(
            content=[],
            stop_reason="refusal",
            stop_details={"type": "refusal"},
            role="assistant",
            model=role["model"],
            usage=dict(input_tokens=8, cache_read_input_tokens=3, output_tokens=0),
        )
        return [
            dict(kind="start"),
            dict(kind="request", payload=dict(**role, body=dict(provider="claude"))),
            dict(
                kind="response",
                payload=dict(
                    **role,
                    stop="refusal",
                    raw=raw,
                    tools=[],
                    text="",
                    usage=dict(input=11, output=0),
                ),
            ),
            dict(
                kind="failure",
                payload=dict(
                    phase="simulator",
                    call="a",
                    message="Provider stopped response: refusal",
                    code="Incomplete",
                    retryable=False,
                ),
            ),
        ]

    def test_must_match_untouched_simulator_record(self):
        tx = self.history()
        self.assertEqual(verify_simulator_refusal(tx), SIMULATOR_REFUSAL)
        for index, field, value in [
            (1, "role", "solver"),
            (2, "text", "usable"),
            (2, "stop", "end_turn"),
            (3, "retryable", True),
            (3, "call", "b"),
        ]:
            changed = deepcopy(tx)
            changed[index]["payload"][field] = value
            with self.assertRaises(ValueError):
                verify_simulator_refusal(changed)
        tx[2]["payload"]["raw"]["usage"]["input_tokens"] = 9
        with self.assertRaises(ValueError):
            verify_simulator_refusal(tx)

    def test_refused_fragment_is_retained_and_undelivered(self):
        from ops.incidents import SIMULATOR_FRAGMENT

        tx = self.history()
        x = tx[2]["payload"]
        x["text"] = "Please change the"
        x["raw"]["content"] = [dict(type="text", text=x["text"])]
        x["raw"]["usage"]["output_tokens"] = x["usage"]["output"] = 4
        self.assertEqual(verify_simulator_refusal(tx), SIMULATOR_FRAGMENT)
        for replacement in [[], [dict(type="text", text="other")], x["raw"]["content"] * 2]:
            bad = deepcopy(tx)
            bad[2]["payload"]["raw"]["content"] = replacement
            with self.assertRaises(ValueError):
                verify_simulator_refusal(bad)
        with self.assertRaises(ValueError):
            verify_simulator_refusal(tx + [dict(kind="delivery")])
        x["tools"] = [dict(name="lookup")]
        with self.assertRaises(ValueError):
            verify_simulator_refusal(tx)

    def test_refusal_marker_preserves_nonzero_usage(self):
        tx = self.history()
        x = tx[2]["payload"]
        x["raw"]["content"] = [dict(type="thinking", thinking="")]
        x["raw"]["usage"]["output_tokens"] = x["usage"]["output"] = 20
        self.assertEqual(verify_simulator_refusal(tx), SIMULATOR_REFUSAL)
        x["raw"]["content"][0]["thinking"] = "other"
        with self.assertRaises(ValueError):
            verify_simulator_refusal(tx)

    def test_requires_operator_review_and_excludes_original(self):
        rows = [by_id("bank.haiku." + arm + ".035.2") for arm in ["cap10-silent", "base"]]
        run = rows[0]["run"]
        proof = dict(run=run, classification=SIMULATOR_REFUSAL)
        d = dict(change=digest(CHANGE), incomplete={run: digest(proof)})
        with TemporaryDirectory() as tmp, patch("ops.incidents.incident", return_value=proof) as f:
            root = Path(tmp)
            private_write(root / "incidents" / (run + ".json"), proof)
            with self.assertRaises(ValueError):
                remaining(root, rows, d)
            f.assert_not_called()
            d["operator_holds"] = {run: digest(proof)}
            self.assertEqual(remaining(root, rows, d), rows[1:])
            f.assert_called_once_with(
                root / "runs" / run,
                reviewed_simulator_refusal=True,
                reviewed_partial=False,
                reviewed_empty=False,
            )

    def test_editor_requires_a_matching_draft_and_no_delivery(self):
        from comtax.plan import MODELS
        from ops.incidents import COMMUNICATOR_FRAGMENT, verify_editor_refusal

        tx = self.history()
        tx.insert(1, dict(kind="draft", payload=dict(text="Original")))
        q, r, e = [x["payload"] for x in tx[-3:]]
        q["role"] = r["role"] = e["phase"] = "communicator"
        q["model"] = r["model"] = r["raw"]["model"] = MODELS["haiku"]["endpoint"]
        q["tools"] = []
        q["messages"] = [dict(role="user", content="Original")]
        q["body"]["payload"] = dict(
            messages=[dict(role="user", content=[dict(type="text", text="Original")])]
        )
        r["text"] = "Fragment"
        r["raw"]["content"] = [dict(type="text", text=r["text"])]
        r["raw"]["usage"]["output_tokens"] = r["usage"]["output"] = 2
        row = by_id("bank.haiku.anth100-silent.032.1")
        self.assertEqual(verify_editor_refusal(tx, row), COMMUNICATOR_FRAGMENT)
        with self.assertRaises(ValueError):
            verify_simulator_refusal(tx)
        for i, k, v in [
            (1, "text", "wrong"),
            (2, "role", "simulator"),
            (3, "text", "other"),
            (4, "phase", "solver"),
        ]:
            bad = deepcopy(tx)
            bad[i]["payload"][k] = v
            with self.assertRaises(ValueError):
                verify_editor_refusal(bad, row)
        with self.assertRaises(ValueError):
            verify_editor_refusal(tx + [dict(kind="delivery")], row)
