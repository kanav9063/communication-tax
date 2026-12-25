import json
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ops.continuity import POLICY, Continuity
from study import bounded


def proof(folder):
    return {"run": folder.name, "outcome": None, "classification": "test"}


class ContinuityTest(TestCase):
    def setUp(self):
        q = TemporaryDirectory()
        self.addCleanup(q.cleanup)
        self.root = Path(q.name)
        self.args = Namespace(root=self.root, jobs=1, first=1, setting="bank")

    def simulate(self, marks, policy=POLICY):
        def single(args, number, job):
            status = marks[number - 1]
            if status == "exception":
                raise RuntimeError("fixture")
            return dict(run=job["run"], ready=status == "complete", status=status)

        jobs = [{"run": f"run{i + 1}"} for i in range(len(marks))]
        with patch("study.capacity"), patch("study.one", side_effect=single) as called:
            result = bounded(self.args, jobs, self.root / "case", policy)
        saved = json.loads((self.root / "case" / "summary.json").read_bytes())
        self.assertEqual(result, saved["done"])
        self.assertEqual(len(saved["records"]), called.call_count)
        return saved

    @patch("ops.continuity.incident", side_effect=proof)
    def test_retain_and_move_to_next(self, checks):
        result = self.simulate(["complete", "failure", "complete"])
        self.assertTrue(result["drained"])
        self.assertFalse(result["done"])
        self.assertIsNone(result["stopped"])
        self.assertEqual(checks.call_count, 1)
        self.assertTrue((self.root / "incidents" / "run2.json").is_file())
        self.assertEqual([j["run"] for j in result["records"]], ["run1", "run2", "run3"])
        self.assertFalse(result["records"][1]["ready"])

    @patch("ops.continuity.incident", side_effect=proof)
    def test_cluster_stops_before_next(self, _):
        result = self.simulate(["complete", "failure", "failure", "complete"])
        self.assertFalse(result["drained"])
        self.assertEqual(result["stopped"], "repeated-no-action")
        self.assertEqual(len(result["records"]), 3)

    @patch("ops.continuity.incident", side_effect=proof)
    def test_spaced_incidents(self, _):
        result = self.simulate(["failure", "complete"] * 3)
        self.assertEqual(result["stopped"], "repeated-no-action")
        self.assertEqual(len(result["records"]), 5)

    @patch("ops.continuity.incident", side_effect=proof)
    def test_old_incidents_expire(self, _):
        result = self.simulate(
            ["failure"] + ["complete"] * 19 + ["failure", "complete", "failure", "complete"]
        )
        self.assertTrue(result["drained"])
        self.assertIsNone(result["stopped"])

    @patch("ops.continuity.incident", side_effect=ValueError("cannot verify"))
    def test_unverified_stop(self, _):
        result = self.simulate(["failure", "complete"])
        self.assertFalse(result["drained"])
        self.assertEqual(result["stopped"], "unverified-incident")
        self.assertFalse((self.root / "incidents").exists())

    @patch("ops.continuity.incident", side_effect=proof)
    def test_original_default_strict(self, checks):
        result = self.simulate(["failure", "complete"], policy=None)
        checks.assert_not_called()
        self.assertEqual(result["stopped"], "review-required")

    def test_authorization_bound(self):
        with self.assertRaises(ValueError):
            Continuity(self.root, dict(POLICY, pause_at=1000))

    def test_operator_stop(self):
        (self.root / "STOP").touch()
        result = self.simulate(["complete"])
        self.assertEqual(result["stopped"], "operator-stop")
        self.assertEqual(result["records"], [])

    def test_worker_fault(self):
        result = self.simulate(["complete", "exception", "complete"])
        self.assertEqual(len(result["records"]), 2)
        self.assertEqual(result["stopped"], "review-required")
