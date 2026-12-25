import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from comtax.fixture import demo, row_for
from comtax.inspect_batch import Cohort, roster
from comtax.ledger import Ledger
from comtax.review import census


class Combined(unittest.TestCase):
    def test_includes_all_models(self):
        opts = dict(wave="P0", setting="bank", repeat=2)
        both = roster(model="all", **opts)["runs"]
        left = roster(model="gemma", **opts)["runs"]
        right = roster(model="haiku", **opts)["runs"]
        self.assertEqual(sorted(both), sorted(left + right))
        self.assertEqual(len(set(both)), len(both))
        self.assertEqual(len(both), 2688)
        for args in [
            dict(model=""),
            dict(model="ALL"),
            dict(model="all", repeat=0),
            dict(model="all", repeat=3),
        ]:
            with self.assertRaises(ValueError):
                roster(**args)

    def test_joint_audit_catches_different_solver_setup(self):
        with (
            TemporaryDirectory() as tmp,
            Ledger(Path(tmp) / "m1.sqlite") as a,
            Ledger(Path(tmp) / "m2.sqlite") as b,
        ):
            rows = [row_for("published." + m + ".base") for m in ["gemma", "haiku"]]
            ids = [r["run"] for r in rows]
            demo(a, rows[0])
            with patch("comtax.fixture.SYSTEM", "Solve the task under a different instruction."):
                demo(b, rows[1])
            for i, log in enumerate([a, b]):
                individual = census(log, [ids[i]], "fixture")
                self.assertTrue(individual["consistency"]["consistent"])
            all_selected = roster(model="all", setting="published", wave="P0", repeat=1)
            joint = Cohort([a, b], all_selected, "fixture")
            report = census(joint, ids, "fixture")
            self.assertEqual(report["status"]["complete"], 2)
            self.assertEqual(joint.outside, 0)
            self.assertFalse(report["consistency"]["consistent"])
            self.assertFalse(report["review_complete"])
            self.assertTrue(
                all("drift_native_system" in reasons for reasons in report["queue"].values())
            )
