"""Admission checks are independent of task outcome, model or score."""

from argparse import Namespace
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.plan import by_id
from comtax.site import private_write
from ops.repo_admission import check_routes
from ops.repo_study import assert_order, names, planned


def sample(setting, arm, number=1):
    return by_id(f"{setting}.haiku.{arm}.{number:03d}.1")


class RepoAdmissionTests(TestCase):
    def test_matched_anchors(self):
        for setting in ("dialogue", "verified", "opening", "pro"):
            pair = [sample(setting, "base"), sample(setting, "cap10")]
            self.assertRaises(ValueError, check_routes, setting, "gemma", pair)
            self.assertRaises(ValueError, check_routes, setting, "haiku", pair[:1])
            self.assertRaises(ValueError, check_routes, setting, "haiku", pair + [pair[0]])
            self.assertRaises(
                ValueError, check_routes, setting, "haiku", [pair[0], sample(setting, "cap10", 2)]
            )
            if setting == "dialogue":
                self.assertRaises(ValueError, check_routes, setting, "haiku", pair)
                pair.append(sample(setting, "cap10-silent"))
            check_routes(setting, "haiku", pair)

    @patch("study.worker_for", return_value=2)
    def test_select_whole_issues_not_specific_conditions(self, _):
        args = Namespace(
            model="haiku",
            setting="verified",
            worker=2,
            wave="P0",
            repeat=1,
            method="solver",
            blocks=2,
        )
        rows = [
            sample("verified", arm, n)
            for n in (3, 2, 1)
            for arm in ("cap10", "base", "literal", "bare")
        ]
        review = {"issues": {rows[i]["task"]: {} for i in [8, 0]}}
        picked = planned(rows, args, review)
        self.assertEqual(picked, [rows[k] for k in (0, 1, 3, 8, 9, 11)])
        self.assertRaises(ValueError, planned, rows[:-1], args, review)
        self.assertRaises(ValueError, planned, rows, args, {"issues": {"wrong": {}}})
        args.worker = 5
        self.assertRaises(ValueError, planned, rows, args, review)

    def test_no_reused_box_ids(self):
        numbers = [v for i in range(300) for v in names(78000, i)]
        self.assertEqual(numbers, list(range(78000, 78600)))
        for invalid in ((0, 1), (10**9, 0), (2, -1)):
            self.assertRaises(ValueError, names, *invalid)

    def test_live_must_match_previously_reviewed_order(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            dry = root / "batches" / "test-dry"
            dry.mkdir(parents=True)
            args = Namespace(
                root=root,
                authorized_study=True,
                batch="test",
                dry_batch="test-dry",
                review=root / "review.json",
            )
            for p in [args.review, dry / "decision.json"]:
                private_write(p, dict(setting="opening"))
            job = dict(
                run="x",
                task="t",
                runtime="r",
                parent=None,
                lane="study",
                attempt=1,
                plan="p",
                metadata=dict(
                    image_digest="i", release_receipt=dict(capacity="t1", provider="test")
                ),
            )
            private_write(dry / "order.json", [job])
            current = deepcopy(job)
            current["metadata"]["release_receipt"]["capacity"] = "t2"
            assert_order(args, [current])
            for key in ("run", "task", "runtime", "lane", "plan", "parent", "attempt"):
                self.assertRaises(ValueError, assert_order, args, [current | {key: "changed"}])
            self.assertRaises(ValueError, assert_order, args, [current, current])
            current["metadata"]["release_receipt"]["provider"] = "bad"
            self.assertRaises(ValueError, assert_order, args, [current])
            args.dry_batch = "../wrong"
            self.assertRaises(ValueError, assert_order, args, [job])
