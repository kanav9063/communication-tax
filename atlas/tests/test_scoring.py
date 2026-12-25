import sqlite3
import tempfile
import unittest
from pathlib import Path

from comtax import scoring
from comtax.audit import inspect
from comtax.fixture import demo, row_for
from comtax.ledger import Ledger


class Diagnostics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Ledger(Path(tmp.name) / "sample.sqlite")
        self.addCleanup(self.log.db.close)

    def test_later(self):
        aid = demo(self.log, row_for("published.gemma.cap10-silent"))
        old = self.log.trace(aid)
        ids = scoring.attach(self.log, aid)
        self.assertEqual(len(ids), 7)
        self.assertEqual(ids, scoring.attach(self.log, aid))
        self.assertEqual(old, self.log.trace(aid))
        self.assertEqual(inspect(self.log, aid)["status"], "complete")

    def test_stages_and_script(self):
        aid = demo(self.log, row_for("published.gemma.base"))
        tx = self.log.trace(aid)
        messages = [v["payload"] for v in tx if v["kind"] == "delivery"]
        messages[0]["text"] = "हाँ hi " + "ok " * 24
        messages[1]["text"] = "- item\n" + "go " * 98
        stats = scoring.describe(tx)
        self.assertEqual(stats["guideline.message"]["value"], 0.5)
        self.assertEqual(stats["guideline.episode"]["value"], 0)
        self.assertEqual(stats["style.list_marker"]["value"], 0.5)
        self.assertGreater(stats["script.devanagari"]["value"], 0)
        self.assertLess(stats["script.latin"]["value"], 1)
        self.assertEqual(stats["work.solver_tools"]["value"], 2)

    def test_analyst(self):
        log = self.log
        aid = demo(log, row_for("hil.gemma.bare"))
        stats = scoring.describe(log.trace(aid))
        self.assertEqual(stats["work.user_questions"]["value"], 1)
        self.assertEqual(stats["work.solver_tools"]["value"], 2)

    def test_empty_and_derived(self):
        for arm in ["base", "cap10-silent"]:
            aid = demo(self.log, row_for("verified.gemma." + arm), empty=True)
            stats = scoring.describe(self.log.trace(aid))
            for name in ("guideline.episode", "script.latin", "style.list_marker"):
                self.assertIsNone(stats[name]["value"])
            if arm != "base":
                self.assertIsNone(stats["work.solver_tools"]["value"])

    def test_extra_score(self):
        aid = demo(self.log, row_for("published.gemma.hinglish"))
        tx = self.log.trace(aid)
        rec = dict(
            metric="extra.naturalness",
            version="1",
            rubric="Fixture rubric",
            value=3,
            scale=[0, 4],
            reviewer="human/synthetic",
            notes="Example annotation only.",
            head=tx[-1]["hash"],
            evidence=[next(x["seq"] for x in tx if x["kind"] == "delivery")],
        )
        scoring.external(self.log, aid, rec)
        for k, v in {
            "head": "unrelated",
            "scale": [1, 1],
            "evidence": [],
            "metric": "integrity",
            "value": 6,
            "notes": "",
        }.items():
            with self.subTest(k=k), self.assertRaises(ValueError):
                scoring.external(self.log, aid, {**rec, k: v})
        with self.assertRaises(sqlite3.IntegrityError):
            scoring.external(self.log, aid, rec)
        scoring.external(self.log, aid, {**rec, "version": "2", "value": None})
        self.assertEqual([x["value"] for x in self.log.scores(aid)], [3, None])
        self.assertEqual(tx, self.log.trace(aid))
