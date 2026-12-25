"""Reject ordinary response loss, answered calls and premature worker errors."""

from unittest import TestCase
from unittest.mock import patch

from comtax.plan import MODELS
from ops.incidents import UNPRICED, reviewed
from ops.relay_stop import RELAY_STOP, verify_relay_stop


class RelayFailureTest(TestCase):
    def setUp(self):
        self.events = [
            dict(kind="start", time="2026-01-01T00:00:00+00:00"),
            dict(kind="request", payload=dict(call="one")),
            dict(kind="response", payload=dict(call="one")),
            dict(
                kind="request",
                payload=dict(role="solver", model=MODELS["gemma"]["endpoint"], call="two"),
            ),
            dict(
                kind="failure",
                time="2026-01-01T00:40:02+00:00",
                payload=dict(
                    phase="solver",
                    call="two",
                    code="ValueError",
                    message="Worker closed or invalid frame",
                    elapsed_ms=35000,
                    retryable=False,
                    http=None,
                    record=None,
                ),
            ),
        ]
        self.row = dict(setting="bank", model="gemma")
        self.total = dict(
            usd_known=0.1, requests=2, unknown_cost=1, missing_response=1, retry_calls=0
        )
        self.receipt = dict(
            worker_error="BrokenPipeError",
            score_count=0,
            elapsed_s=2410,
            restored=False,
            cost=dict(total=self.total),
        )

    def test_requires_oversight(self):
        self.assertEqual(verify_relay_stop(self.events, self.row, self.receipt), RELAY_STOP)
        self.assertIn(RELAY_STOP, UNPRICED)
        with patch("ops.incidents.incident") as inspect:
            reviewed("folder", dict(classification=RELAY_STOP))
            inspect.assert_called_once_with("folder", reviewed_relay=True)

    def test_other_timeouts_and_scores_rejected(self):
        for update in [
            dict(elapsed_s=180),
            dict(elapsed_s=2450),
            dict(score_count=1),
            dict(restored=True),
            dict(worker_error="RuntimeError"),
        ]:
            with self.assertRaises(ValueError):
                verify_relay_stop(self.events, self.row, self.receipt | update)
        with self.assertRaises(ValueError):
            verify_relay_stop(self.events, self.row | dict(setting="sql"), self.receipt)
        self.events[-1]["time"] = "2026-01-01T00:39:00+00:00"
        with self.assertRaises(ValueError):
            verify_relay_stop(self.events, self.row, self.receipt)

    def test_only_one_unpriced_call(self):
        for update in [
            dict(unknown_cost=0),
            dict(missing_response=2),
            dict(requests=1),
            dict(retry_calls=1),
        ]:
            with self.assertRaises(ValueError):
                verify_relay_stop(
                    self.events, self.row, self.receipt | dict(cost=dict(total=self.total | update))
                )
        for key, v in (
            ("call", "one"),
            ("phase", "user"),
            ("code", "Incomplete"),
            ("retryable", True),
            ("message", "Other failure"),
        ):
            events = self.events[:-1] + [
                self.events[-1] | dict(payload=self.events[-1]["payload"] | {key: v})
            ]
            with self.assertRaises(ValueError):
                verify_relay_stop(events, self.row, self.receipt)
        self.events[2]["payload"]["call"] = "two"
        with self.assertRaises(ValueError):
            verify_relay_stop(self.events, self.row, self.receipt)
