"""An incomplete, retired, open or misplaced run cannot close an assignment."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from comtax.plan import by_id
from ops.reconcile import EVIDENCE, archived, census, inspect_folder


class ReconciliationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "runs"
        self.source.mkdir()
        self.rows = [
            by_id("published.haiku." + arm + ".001.1")
            for arm in ["base", "bare", "literal", "bare-silent"]
        ]

    @patch("ops.reconcile.worker_for", return_value=2)
    def test_coverage(self, _):
        for r in self.rows[1:]:
            (self.source / r["run"]).mkdir()
        report = census(self.root, 2, [], self.rows)
        self.assertEqual(report["counts"], {"unstarted": 1, "open": 2})
        self.assertEqual(report["complete_blocks"], 0)
        self.assertEqual(len(report["retired"]), 1)
        self.assertEqual(report["usage"], {})
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            census(self.root, 2, [], self.rows + self.rows[:1])

    @patch("ops.reconcile.worker_for", return_value=3)
    def test_foreign(self, _):
        (self.source / self.rows[0]["run"]).mkdir()
        with self.assertRaisesRegex(ValueError, "foreign"):
            census(self.root, 2, [], self.rows)

    def test_changed_replica(self):
        p = self.root / "data" / "r"
        q = self.root / "copies" / "r"
        p.mkdir(parents=True)
        q.mkdir(parents=True)
        for file in EVIDENCE:
            for folder in [p, q]:
                (folder / file).write_bytes(b"test")
        self.assertFalse(archived(p, []))
        self.assertTrue(archived(p, [q.parent]))
        (q / "worker.log").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "Replica"):
            archived(p, [q.parent])

    def test_torn_write(self):
        row = self.rows[0]
        p = self.source / row["run"]
        p.mkdir()
        (p / "job.json").write_text("{}")
        self.assertEqual(inspect_folder(p, row, 2, [])[0], "open")
        (p / "receipt.json").write_text("{")
        self.assertEqual(inspect_folder(p, row, 2, [])[0], "hold")

    @patch("ops.reconcile.worker_for", return_value=2)
    @patch("ops.reconcile.closed")
    def test_outcomes_irrelevant(self, close, _):
        close.side_effect = [
            ("closed", dict(usd=1, calls=2)),
            ("incomplete", dict(usd=0.5, calls=1)),
        ]
        for row in self.rows[:2]:
            folder = self.source / row["run"]
            folder.mkdir()
            (folder / "receipt.json").write_text("{}")
        report = census(self.root, 2, [], self.rows[:2])
        self.assertEqual(report["counts"], {"closed": 1, "incomplete": 1})
        self.assertEqual(report["usage"], {"usd": 1.5, "calls": 3})
        self.assertEqual(report["complete_blocks"], 0)
