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
