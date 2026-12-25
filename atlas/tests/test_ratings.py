from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from comtax.ledger import Ledger, digest
from comtax.plan import by_id
from comtax.site import private_write
from ops import ratings as r


class ReviewTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = "published.haiku.base.001.1"
        self.edit = "published.haiku.bare-silent.001.1"
        self.missing = "published.haiku.bare.001.1"
        self.files = self.root / "files"
        self.pack = self.root / "review"
        self.args = dict(
            lane="study", goal="communication", runs=[self.base, self.edit, self.missing], seed="r1"
        )
        for run in [self.base, self.edit]:
            with Ledger(self.files / (run + ".sqlite")) as db:
                aid = db.start("study", run, dict(assignment=by_id(run)))
                db.event(aid, "user", text="My phone is offline.")
                draft = "Please check the airplane icon."
                db.event(aid, "draft", event=1, text=draft)
                db.event(
                    aid,
                    "delivery",
                    event=1,
                    text="Check airplane mode." if run == self.edit else draft,
                    edited=run == self.edit,
                    draft_hash=digest(draft),
                    stage="intermediate",
                )
                db.event(aid, "user", text="Never reveal future context.")
                db.event(aid, "finish", outcome=int(run == self.base))

    def prepare(self, goal="communication"):
        result = r.write_pack(self.files, self.pack, **{**self.args, "goal": goal})
        items = r.load(self.pack / "reader.json")
        self.assertEqual(result["status"]["unavailable"], 1)
        return items

    @staticmethod
    def answers(items):
        return [
            dict(
                ticket=p["ticket"],
                rating=3,
                reason="judged",
                note="Concrete action",
                quote=p["reply"],
                **({"source_quote": "airplane icon"} if "source" in p else {}),
            )
            for p in items
        ]

    def test_blind_replay(self):
        items = self.prepare()
        self.assertEqual(len(items), 2)
        self.assertTrue(
            all(
                set(p) == {"ticket", "version", "task", "history", "reply", "rubric"} for p in items
            )
        )
        for excluded in ["Never reveal", self.base, self.edit, "outcome", "solver", "arm"]:
            self.assertNotIn(excluded, str(items))
        self.assertEqual(items, r.build(self.files, **self.args)[1])
        private_write(self.root / "answers", self.answers(items)[::-1])
        result = r.grade(
            self.files,
            self.pack,
            self.root / "answers",
            self.root / "graded",
            reviewer="judge/test",
        )
        self.assertEqual(result, dict(tickets=2, episodes=2))
        name = self.base + ".sqlite"
        with (
            Ledger(self.files / name, read_only=True) as s,
            Ledger(self.root / "graded" / name, read_only=True) as d,
        ):
            [(aid, *_)] = s.attempts()
            self.assertEqual(s.trace(aid), d.trace(aid))
            self.assertEqual(s.scores(aid), [])
            [grade] = d.scores(aid)
            self.assertEqual(grade["value"], 1)
            self.assertEqual(grade["evidence"], [3])

    def test_unsafe_review_batch(self):
        for runs in [
            [self.base] * 2,
            [self.edit, "published.gemma.bare.001.1"],
            [self.base, "published.haiku.bare.002.1"],
        ]:
            with self.assertRaises(ValueError):
                r.build(self.files, **{**self.args, "runs": runs})
        items = self.prepare()
        bad = self.answers(items)
        bad[1]["quote"] = "invented"
        private_write(self.root / "answers", bad)
        with self.assertRaises(ValueError):
            r.grade(
                self.files,
                self.pack,
                self.root / "answers",
                self.root / "out",
                reviewer="judge/test",
            )
        self.assertFalse((self.root / "out").exists())
        with self.assertRaises(ValueError):
            r.response_map(items, [bad[0], bad[0]])

    def test_fidelity(self):
        items = self.prepare("fidelity")
        self.assertEqual(len(items), 1)
        response = self.answers(items)
        [a] = r.response_map(items, response).values()
        self.assertIn("airplane icon", a["note"])
        response[0]["source_quote"] = "changed"
        with self.assertRaises(ValueError):
            r.response_map(items, response)

    def test_mixing_requires_reader(self):
        items = self.prepare("hinglish")
        private_write(self.root / "answers", self.answers(items))
        with self.assertRaises(ValueError):
            r.grade(
                self.files,
                self.pack,
                self.root / "answers",
                self.root / "out",
                reviewer="human/test",
            )

    def test_agreement(self):
        items = self.prepare()
        a, b = self.answers(items), self.answers(items)
        self.assertIsNone(r.agreement(items, a, b)["linear_kappa"])
        a[0]["rating"] = 1
        b[1]["rating"] = 1
        stats = r.agreement(items, a, b)
        self.assertEqual(stats["pass_agreement"], 0)
        self.assertEqual(stats["linear_kappa"], -1)
        a[0].update(rating=None, reason="no_opportunity")
        b[0].update(rating=None, reason="insufficient_context")
        b[1].update(rating=None, reason="no_opportunity")
        result = r.agreement(items, a, b)
        self.assertEqual(
            [result[x] for x in ("jointly_rated", "both_null", "one_null", "null_reasons_agree")],
            [0, 1, 1, 0],
        )
        self.assertIsNone(result["absolute_error"])

    def test_matched_style_pilots(self):
        from unittest.mock import patch

        from ops.qualification import verify_style

        rows = [
            by_id("published.haiku." + arm + ".001.1")
            for arm in ("base", "simple-skill", "simple-skill-silent")
        ]
        source = self.root / "stub"
        source.write_text("Fixture")
        with self.assertRaises(ValueError):
            verify_style(rows[1], None, rows)
        with patch("comtax.optional_style.placeholder", return_value=False):
            verify_style(rows[1], source, rows)
            with self.assertRaises(ValueError):
                verify_style(rows[1], source, rows[:2])
        verify_style(rows[0], None, [])
