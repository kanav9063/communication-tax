"""Enrollment amendments keep task order, historical IDs and unsuccessful trials."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import by_id, read
from ops.intake import CHANGE, active, inventory, remaining
from ops.packets import export
from study import select


class EnrollmentTest(unittest.TestCase):
    def test_active_inventory(self):
        receipt = read("checks/enrollment.json")
        self.assertEqual(inventory(), receipt)
        self.assertEqual(receipt["records"], 92392)
        self.assertEqual(receipt["records"] + sum(receipt["retired"].values()), 100856)

    @patch("study.worker_for", return_value=2)
    def test_filter_only_the_literal_pair(self, _):
        rows = [
            by_id(f"published.gemma.{arm}.{i:03d}.1")
            for i in (3, 5)
            for arm in ("literal-silent", "base", "literal", "plain", "plain-silent")
        ]
        self.assertFalse(active(rows[0]))
        selected = select(
            rows,
            setting="published",
            model="gemma",
            wave="P0",
            worker=2,
            repeat=1,
            offset=0,
            blocks=2,
        )
        self.assertEqual(selected, [rows[i] for i in (1, 3, 4, 6, 8, 9)])
        with self.assertRaises(ValueError):
            remaining(Path("."), rows, {"change": digest(CHANGE)})

    def test_previously_closed_set_must_match(self):
        rows = [by_id(f"published.gemma.{arm}.001.1") for arm in ("base", "cap10")]
        decision = {"change": digest(CHANGE)}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(remaining(root, rows, decision), rows)
            with self.assertRaises(ValueError):
                remaining(root, rows, {})
            seen = {rows[0]["run"]: "f" * 64}
            with patch("ops.intake.prior_heads", return_value=seen):
                with self.assertRaises(ValueError):
                    remaining(root, rows, decision)
                self.assertEqual(remaining(root, rows, dict(decision, completed=seen)), rows[1:])

    def test_export_isolated_and_duplicate_free(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = "published.gemma.base.001.1"
            row = {"run": run, "status": "failure", "scores": []}
            with patch("ops.packets.checked_rows", return_value=[row]):
                result = export([root / run], "study", root / "packets")
                self.assertEqual(result, {"files": 1, "failure": 1, "scores": 0})
                with self.assertRaises(ValueError):
                    export([root / run, root / run], "study", root / "repeat")
                with self.assertRaises(FileExistsError):
                    export([root / run], "study", root / "packets")
