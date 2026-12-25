"""Recover an unpriced timeout only by explicit review."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from comtax.ledger import digest
from ops.health import classify
from ops.incidents import (
    RATE_LIMIT,
    READ_TIMEOUT,
    SERVICE_UNAVAILABLE,
    verify_rate_limit,
    verify_timeout,
    verify_unavailable,
)


class TransportTest(TestCase):
    def setUp(self):
        self.events = [
            dict(kind="request", payload=dict(call="first")),
            dict(kind="response", payload=dict(call="first")),
            dict(kind="request", payload=dict(call="last", role="solver")),
            dict(
                kind="failure",
                payload=dict(
                    phase="solver",
                    call="last",
                    code="ProviderFailure",
                    message="Vertex request failed (ReadTimeout)",
                    http=None,
                    retryable=True,
                    elapsed_ms=120001,
                ),
            ),
        ]
        self.total = dict(requests=2, usd_known=0.4, missing_response=1, unknown_cost=1)

    def test_only_the_final_request_is_missing(self):
        self.assertEqual(verify_timeout(self.events, self.total), READ_TIMEOUT)
        for wrong in (
            dict(retry_calls=1),
            dict(unknown_cost=0),
            dict(requests=1),
            dict(missing_response=2),
        ):
            self.assertRaises(ValueError, verify_timeout, self.events, self.total | wrong)
        self.assertRaises(ValueError, verify_timeout, self.events[1:], self.total)
        for key, value in (
            ("call", "first"),
            ("http", 403),
            ("retryable", False),
            ("message", "other"),
        ):
            self.assertRaises(
                ValueError,
                verify_timeout,
                self.events[:-1]
                + [dict(kind="failure", payload=self.events[-1]["payload"] | {key: value})],
                self.total,
            )

    def test_429_needs_its_own_terminal_proof(self):
        def rejected(**changes):
            e = self.events[-1]["payload"] | dict(message="Vertex returned HTTP 429", http=429)
            return self.events[:-1] + [dict(kind="failure", payload=e | changes)]

        self.assertEqual(verify_rate_limit(rejected(), self.total), RATE_LIMIT)
        self.assertRaises(ValueError, verify_timeout, rejected(), self.total)
        self.assertRaises(ValueError, verify_rate_limit, self.events, self.total)
        self.assertRaises(
            ValueError, verify_rate_limit, rejected(), self.total | dict(retry_calls=1)
        )
        for mutation in [
            dict(http=403),
            dict(http=None),
            dict(message="wrong"),
            dict(phase="other"),
            dict(call="next"),
            dict(retryable=False),
        ]:
            self.assertRaises(ValueError, verify_rate_limit, rejected(**mutation), self.total)

    def test_503_must_be_distinct_from_timeout_or_429(self):
        e = self.events[-1]["payload"] | dict(message="Vertex returned HTTP 503", http=503)

        def cut(**override):
            return self.events[:-1] + [dict(kind="failure", payload=e | override)]

        self.assertEqual(verify_unavailable(cut(), self.total), SERVICE_UNAVAILABLE)
        self.assertRaises(ValueError, verify_timeout, cut(), self.total)
        self.assertRaises(ValueError, verify_rate_limit, cut(), self.total)
        for change in [
            dict(http=429),
            dict(message="Vertex returned HTTP 429"),
            dict(call="first"),
            dict(phase="simulator"),
            dict(retryable=False),
        ]:
            self.assertRaises(ValueError, verify_unavailable, cut(**change), self.total)
        self.assertRaises(
            ValueError, verify_unavailable, cut(), self.total | dict(missing_response=0)
        )

    def test_only_an_exact_marker_accepts_an_unpriced_failure(self):
        with TemporaryDirectory() as tmp:
            name = "bank.haiku.base.001.1"
            folder = Path(tmp) / "runs" / name
            folder.mkdir(parents=True)
            p = folder / "receipt.json"
            receipt = dict(
                audit=dict(status="failure", head="h"),
                cost=dict(total=self.total),
                run=name,
                lane="study",
            )
            p.write_text(json.dumps(receipt))
            self.assertEqual(classify(p, set())[0], "hold")
            proof = Path(tmp) / "incidents" / (name + ".json")
            proof.parent.mkdir()
            proof.write_text(
                json.dumps(
                    dict(
                        classification=READ_TIMEOUT,
                        head="h",
                        outcome=None,
                        run=name,
                        receipt=digest(receipt),
                    )
                )
            )
            self.assertEqual(classify(p, {name}), ("incomplete", 0, 2, 0.4, False))
            p.write_text(json.dumps(receipt | dict(elapsed_s=5)))
            self.assertEqual(classify(p, {name})[0], "hold")
