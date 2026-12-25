"""A planned pause must never hide a lost worker or look like a scored trial."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from comtax.ledger import digest
from comtax.plan import by_id
from comtax.routing import plan_hash
from ops.health import snapshot
from ops.intake import CHANGE, paused, remaining


class PauseTest(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "runs").mkdir()
        (self.root / "pauses").mkdir()
        self.file = self.root / "pauses" / "pause.json"
        self.run = "bank.haiku.base.001.1"
        self.other = "bank.haiku.cap10.001.1"
        self.data = dict(
            plan=plan_hash(),
            worker=2,
            reason="simulator-refusal",
            schema="comtax.pause/1",
            since="2026-12-25T00:00:00Z",
            runs=[self.run],
        )
        self.file.write_text(json.dumps(self.data))

    def test_block(self):
        decision = {"change": digest(CHANGE), "worker": 2}
        self.assertRaisesRegex(
            ValueError, "Paused task", remaining, self.root, [by_id(self.run)], decision
        )
        rows = [by_id(self.other)]
        self.assertEqual(rows, remaining(self.root, rows, decision))

    def test_integrity(self):
        for p in [
            dict(plan="changed"),
            dict(worker=3),
            dict(runs=[self.run] * 2),
            dict(reason="score"),
            dict(since="2011-01-01"),
            dict(runs=[]),
        ]:
            self.file.write_text(json.dumps(self.data | p))
            self.assertRaises(ValueError, paused, self.root, 2)

    def test_only_untouched_ids(self):
        folder = self.root / "batches" / "interrupted"
        folder.mkdir(parents=True)
        (folder / "summary.json").write_text('{"drained":false}')
        (folder / "order.json").write_text(json.dumps([{"run": k} for k in (self.run, self.other)]))
        group = "bank.haiku.P0.1.solver"
        with patch(
            "ops.health.expected", return_value=({self.run: group, self.other: group}, set())
        ):
            report = snapshot(self.root, 2)
            self.assertEqual(report["states"], {"unstarted": 2})
            self.assertEqual(report["paused"], 1)
            self.assertIn(["unfinished-batch", "interrupted", 1, self.other], report["problems"])
            (self.root / "runs" / self.run).mkdir()
            report = snapshot(self.root, 2)
            self.assertEqual(report["paused"], 0)
            self.assertIn(["paused-work-active", self.run], report["problems"])
