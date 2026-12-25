"""Process exit is distinct from an absent grade or an invalid action."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from comtax.ledger import digest
from ops.postclose import NAME, database, eligible, file_hash, read_receipt


class Postclose(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name) / "bank.gemma.bare.001.1"
        self.d.mkdir()
        self.raw = dict(
            lane="study",
            run=self.d.name,
            score_count=10,
            worker_error="TimeoutExpired",
            restored=False,
            audit=dict(status="complete", head="a" * 64, aid="study:" + self.d.name + ":1"),
            cost=dict(total=dict(usd_known=0.1, requests=2)),
        )
        for file, obj in (("job.json", {}), ("receipt.json", self.raw)):
            (self.d / file).write_text(json.dumps(obj))
        (self.d / "copy.sqlite").write_bytes(b"original")

    def test_not_a_recovery_for_missing_or_failed_jobs(self):
        eligible(self.raw, self.d.name)
        for field, value in (
            ("worker_error", "RuntimeError"),
            ("restored", True),
            ("lane", "pilot"),
            ("score_count", 0),
            ("audit", dict(status="failure")),
            ("cost", dict(total=dict(missing_response=1))),
        ):
            with self.assertRaises(ValueError):
                eligible(dict(self.raw, **{field: value}), self.d.name)

    def test_wall_limit_requires_a_sealed_billed_attempt_and_consistent_clocks(self):
        raw = dict(
            self.raw,
            worker_error="ValueError",
            elapsed_s=2405,
            cost=dict(total=dict(usd_known=1, requests=20, ms=2373000)),
        )
        eligible(raw, self.d.name)
        for change in (
            dict(worker_error="RuntimeError"),
            dict(elapsed_s=2399.99),
            dict(elapsed_s=2409),
            dict(cost=dict(total=dict(usd_known=1, requests=20, ms=200000))),
            dict(cost=dict(total=dict(usd_known=1, requests=20, ms=2406000))),
            dict(score_count=9),
            dict(grading_error="ValueError"),
            dict(audit=dict(status="failure")),
            dict(restored=True),
        ):
            with self.assertRaises(ValueError):
                eligible(dict(raw, **change), self.d.name)
        other = "verified.haiku.base.003.2"
        with self.assertRaises(ValueError):
            eligible(
                dict(raw, run=other, audit=dict(raw["audit"], aid="study:" + other + ":1")), other
            )

    def test_confirmation_is_explicit_for_manual_wall_limit_replay(self):
        raw = dict(
            self.raw,
            worker_error="ValueError",
            elapsed_s=2405,
            cost=dict(total=dict(usd_known=1, requests=20, ms=2373000)),
        )
        (self.d / "receipt.json").write_text(json.dumps(raw))
        self.assertFalse(read_receipt(self.d)["restored"])
        (self.d / "replayed.sqlite").write_bytes(b"separate replay")
        proof = dict(
            schema=NAME,
            receipt=digest(raw),
            job=digest({}),
            head=raw["audit"]["head"],
            run=self.d.name,
            new_count=20,
            input=file_hash(self.d / "copy.sqlite"),
            output=file_hash(self.d / "replayed.sqlite"),
        )
        path = self.d / "postclose.json"
        path.write_text(json.dumps(proof))
        with self.assertRaises(ValueError):
            read_receipt(self.d)
        path.write_text(json.dumps(dict(proof, confirmation="offline-replay-only")))
        self.assertEqual(read_receipt(self.d)["original_worker_error"], "ValueError")
        self.assertFalse(json.loads((self.d / "receipt.json").read_bytes())["restored"])

    def test_separate_evidence_and_both_digests_required(self):
        self.assertEqual(read_receipt(self.d), self.raw)
        self.assertEqual(database(self.d).name, "copy.sqlite")
        (self.d / "replayed.sqlite").write_bytes(b"second")
        with self.assertRaises(ValueError):
            read_receipt(self.d)
        proof = dict(
            schema=NAME,
            receipt=digest(self.raw),
            job=digest({}),
            head="a" * 64,
            run=self.d.name,
            new_count=20,
            input=file_hash(self.d / "copy.sqlite"),
            output=file_hash(self.d / "replayed.sqlite"),
        )
        (self.d / "postclose.json").write_text(json.dumps(proof))
        verified = read_receipt(self.d)
        self.assertEqual(verified["score_count"], 20)
        self.assertEqual(verified["original_worker_error"], "TimeoutExpired")
        self.assertEqual(json.loads((self.d / "receipt.json").read_bytes()), self.raw)
        for f in (self.d / "copy.sqlite", self.d / "replayed.sqlite"):
            before = f.read_bytes()
            f.write_bytes(b"other")
            with self.assertRaises(ValueError):
                read_receipt(self.d)
            f.write_bytes(before)
