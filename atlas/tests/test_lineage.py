"""Keep a sealed input beside its edit without counting the problem twice."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.audit import inspect
from comtax.custody import inventory
from comtax.dispatch import endpoints, job_for
from comtax.fixture import demo
from comtax.ledger import Ledger
from comtax.plan import by_id
from comtax.relay import serve
from comtax.scripted_wire import Offline
from comtax.site import private_write
from ops.lineage import (
    check_parent,
    copy_parent,
    expense,
    sufficient_count,
    targets,
    verified_measures,
)
from ops.packets import checked_rows
from study import select


class LineageTest(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name)
        self.base = by_id("sql.haiku.base.001.1")
        self.edit = by_id("sql.haiku.bare-silent.001.1")

    def make(self, empty=False):
        base = self.path / self.base["run"]
        base.mkdir()
        child = self.path / self.edit["run"]
        child.mkdir()
        source = job_for(base.name, "fixture", {})
        private_write(base / "job.json", source)
        with Ledger(base / "copy.sqlite") as log:
            aid = demo(log, self.base, empty=empty)
            native = inspect(log, aid)
            original = inventory(log)
            private_write(
                base / "receipt.json",
                dict(
                    lane="fixture",
                    run=base.name,
                    audit=native,
                    score_count=len(log.scores(aid)),
                    restored=True,
                ),
            )
        job = job_for(child.name, "fixture", {}, parent=aid)
        private_write(child / "job.json", job)
        dry = check_parent(base, job)
        self.assertEqual(dry, copy_parent(base, child / "copy.sqlite", job))
        with Ledger(child / "copy.sqlite") as log:
            ident = demo(log, self.edit)
            outcome = inspect(log, ident)
            private_write(
                child / "receipt.json",
                dict(lane="fixture", run=child.name, audit=outcome, score_count=0, restored=True),
            )
            self.assertEqual(inventory(log)["counts"]["attempts"], 2)
            self.assertEqual([r[0] for r in targets(log, child.name)], [ident])
            self.assertIsNone(outcome["outcome"])
            self.assertEqual(
                expense(log, "fixture", child.name)["total"].get("requests", 0), int(not empty)
            )
            self.assertRaises(ValueError, targets, log, base.name)
            self.assertRaises(ValueError, targets, log, "sql.haiku.bare-silent.002.1")
        with Ledger(base / "copy.sqlite", read_only=True) as log:
            self.assertEqual(original, inventory(log))
        return child

    def test_separate_final(self):
        folder = self.make()
        with self.assertRaisesRegex(ValueError, "Wrong scope"):
            checked_rows(folder, "fixture")

        def local(log, aid):
            record = inspect(log, aid)
            return dict(run=record["run"], status=record["status"], head=record["head"], events=[])

        with patch("ops.packets.sample", side_effect=local):
            result = checked_rows(folder, "fixture")
        self.assertEqual([r["run"] for r in result], [self.edit["run"]])

    def test_two_process_edit(self):
        """A fresh isolated worker may see one sealed source. It cannot solve again."""
        self.make()
        parent = self.path / self.base["run"]
        journal = self.path / "relay.sqlite"
        run = self.edit["run"]
        job = job_for(run, "fixture", {}, parent="fixture:" + self.base["run"] + ":1")
        copy_parent(parent, journal, job)
        client = Offline({None: ["I verified the query."]})
        with subprocess.Popen(
            [sys.executable, "-B", "-m", "comtax.relay", str(journal)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as child:
            try:
                info = serve(
                    child.stdout,
                    child.stdin,
                    journal,
                    job,
                    client,
                    {key: 1 for key in endpoints(self.edit)},
                )
            finally:
                child.stdin.close()
                child.wait(timeout=6)
            self.assertEqual(child.returncode, 0)
        self.assertEqual(info["status"], "complete")
        self.assertIsNone(info["outcome"])
        self.assertEqual(info["calls"], {"communicator": 1})
        self.assertEqual(client.scripts[None], [])
        with Ledger(journal, read_only=True) as log:
            self.assertEqual(len(targets(log, run)), 1)
            self.assertEqual(expense(log, "fixture", run)["total"].get("requests"), 1)

        folder = self.path / run
        receipt = dict(lane="fixture", run=run, audit=info, score_count=10)
        with patch("ops.lineage.postclose.database", return_value=journal):
            self.assertTrue(verified_measures(folder, receipt, "conditional"))
            self.assertFalse(verified_measures(folder, receipt, "solver"))
            original = Ledger.scores

            def duplicated(log, ident):
                scores = original(log, ident)
                if ident == info["aid"]:
                    scores[-1] = scores[0]
                return scores

            with patch.object(Ledger, "scores", duplicated):
                self.assertFalse(verified_measures(folder, receipt, "conditional"))

    def test_counts_are_specific_to_the_assignment(self):
        for count in (0, 9, 10, 11, 17):
            self.assertEqual(sufficient_count(dict(score_count=count), "solver"), count > 10)
            self.assertEqual(sufficient_count(dict(score_count=count), "conditional"), count == 10)
        self.assertFalse(sufficient_count(dict(score_count=10), "unknown"))

    def test_no_final(self):
        folder = self.make(empty=True)
        with Ledger(folder / "copy.sqlite", read_only=True) as log:
            self.assertEqual(
                expense(log, "fixture", folder.name)["total"], {"requests": 0, "usd_known": 0}
            )

    @patch("study.worker_for", return_value=2)
    def test_order_and_distinct_methods(self, _):
        options = dict(
            setting="sql", model="haiku", worker=2, wave="P0", repeat=1, offset=0, blocks=1
        )
        arms = ["base", "cap10", "bare", "cap10-silent", "bare-silent", "literal", "literal-silent"]
        rows = [by_id(f"sql.haiku.{a}.001.1") for a in arms]
        self.assertEqual(select(rows, **options), rows[:3])
        self.assertEqual(select(rows, **options, method="conditional"), rows[3:5])
        self.assertRaises(ValueError, select, rows[:3], **options, method="conditional")
