"""Observability must never infer a win, a retry or a release."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ops.health import classify, expected, open_age, snapshot


class Health(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.run = "bank.haiku.base.001.1"
        self.path = self.root / "runs" / self.run
        self.path.mkdir(parents=True)
        self.data = dict(
            lane="study",
            run=self.run,
            audit=dict(status="complete", outcome=0),
            score_count=17,
            restored=True,
            cost=dict(total=dict(requests=12, usd_known=1.41)),
        )
        self.receipt = self.path / "receipt.json"
        self.receipt.write_text(json.dumps(self.data))

    def test_incorrect_is_a_result(self):
        self.assertEqual(classify(self.receipt, set()), ("complete", 0, 12, 1.41, True))
        self.data["cost"]["total"]["missing_response"] = 1
        self.receipt.write_text(json.dumps(self.data))
        self.assertEqual(classify(self.receipt, set())[0], "hold")

    def test_no_artificial_zeros(self):
        self.data["audit"]["status"] = "failure"
        self.receipt.write_text(json.dumps(self.data))
        self.assertEqual(classify(self.receipt, set())[0], "hold")
        self.assertEqual(classify(self.receipt, {self.run})[0], "incomplete")

    def test_live_writer(self):
        self.receipt.unlink()
        wal = self.path / "run.sqlite-wal"
        wal.write_text("time")
        os.utime(wal, (700, 700))
        os.utime(self.path, (100, 100))
        self.assertEqual(open_age(self.path, 705), 5)

    def test_worker_counts(self):
        groups = set()
        main = 0
        for w, number in [(2, 21886), (3, 21916), (4, 24295), (5, 24295)]:
            runs, retired = expected(w)
            self.assertEqual(number, len(runs))
            self.assertFalse(groups.intersection(runs))
            self.assertFalse(set(runs).intersection(retired))
            groups.update(runs)
            main += sum(
                g.split(".")[0] in ("bank", "published", "revised") and ".P0." in g
                for g in runs.values()
            )
        self.assertEqual(len(groups), 92392)
        self.assertEqual(main, 22472)

    def test_unplanned_exit(self):
        self.receipt.unlink()
        os.utime(self.path, (90, 90))
        with patch(
            "ops.health.expected", return_value=({self.run: "bank.haiku.P0.1.solver"}, set())
        ):
            snap = snapshot(self.root, 2, now=7200)
        self.assertIn(["orphan", self.run], snap["problems"])
        self.assertIn(["inactive-journal", self.run, 7110], snap["problems"])
        self.assertEqual(snap["states"], {"running": 1})

    def test_drained_interruption_cannot_disappear(self):
        from ops.health import unattended

        b = self.root / "batches" / "paused"
        b.mkdir(parents=True)
        missing = "bank.haiku.plain.001.1"
        retired = "bank.haiku.literal.001.1"
        known = {self.run, missing}
        (b / "summary.json").write_text(json.dumps({"done": False, "drained": False}))
        (b / "order.json").write_text(
            json.dumps([{"run": r} for r in [self.run, missing, retired]])
        )
        self.assertEqual(
            unattended(self.root, known, {self.run}, {}),
            [["unfinished-batch", "paused", 1, missing]],
        )
        self.assertEqual(unattended(self.root, known, {self.run}, {missing: ("new", True)}), [])
        self.assertEqual(unattended(self.root, known, known, {}), [])
        self.assertTrue(unattended(self.root, known, {self.run}, {missing: ("new", False)}))

    def test_restart_counts_launched_slots_and_checks_authorized_ceiling(self):
        from ops.health import queues

        batch = self.root / "batches" / "resume"
        batch.mkdir(parents=True)
        record = [{"run": self.run, "metadata": {"worker": 2}}]
        (batch / "order.json").write_text(json.dumps(record))
        (batch / "decision.json").write_text(json.dumps({"worker": 2, "limits": {"jobs": 2}}))
        for count in (1, 2, True, 0, 3, 1.5):
            (batch / "evidence.json").write_text(json.dumps({"capacity": {"parallel": count}}))
            with self.subTest(count=count), patch("ops.health.is_running", return_value=True):
                if type(count) is int and count in (1, 2):
                    _, batches, problems = queues(self.root, 2, {self.run})
                    self.assertEqual(batches["resume"]["slots"], count)
                    self.assertFalse(problems)
                else:
                    with self.assertRaisesRegex(ValueError, "Invalid launch capacity"):
                        queues(self.root, 2, {self.run})
