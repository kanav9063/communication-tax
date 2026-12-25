"""Exercise public analysis surfaces against disposable sealed journals."""

import sqlite3
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.analysis import attach_metrics
from comtax.custody import finance, inventory, snapshot, verify_copy
from comtax.fixture import Script, demo, row_for
from comtax.forecast import P, allow_start, forecast, resource_check
from comtax.inspect_batch import checked_roster, complete_batch, roster, visible_turns
from comtax.ledger import Ledger
from comtax.review import cast, census, packet
from comtax.routing import Session
from comtax.site import private_write, public_events


class Evidence(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.path = Path(stack.enter_context(TemporaryDirectory()))
        self.files = [self.path / f"journal{i}.sqlite" for i in (1, 2)]
        self.log, self.other = [stack.enter_context(Ledger(p)) for p in self.files]

    def test_snapshot(self):
        a = demo(self.log, row_for("hil.haiku.cap10-silent"))
        attach_metrics(self.log, a)
        original = inventory(self.log)
        f = self.path / "cold"
        record = snapshot(self.log, f)
        self.assertEqual(original, record["inventory"])
        self.assertEqual(original, verify_copy(f))
        self.assertEqual((f / "receipt.json").stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            snapshot(self.log, f)
        with (f / "evidence.sqlite").open("ab") as stream:
            stream.write(b"x")
        with self.assertRaises(ValueError):
            verify_copy(f)

    def test_receipts_incomplete_spend(self):
        r = row_for("published.haiku.cap10-silent")
        with self.assertRaises(TimeoutError):
            with Session(
                self.log,
                r,
                Script(solver=["Did it work?"], communicator=[TimeoutError("timeout")]),
                "system",
                {},
            ) as s:
                s.user("No")
                s.deliver("end", s.solve().text)
        demo(self.log, r, attempt=2, retry_reason="timeout")
        cost = finance(self.log, "fixture")
        self.assertEqual(cost["total"]["unknown_cost"], 1)
        self.assertEqual(cost["total"]["missing_response"], 1)
        self.assertGreater(cost["total"]["retry_calls"], 0)
        self.assertGreater(cost["total"]["usd_known"], 0)
        self.assertEqual(inventory(self.log)["counts"]["attempts"], 2)

    def test_blinded_question(self):
        a = demo(self.log, row_for("hil.haiku.cap10-silent"))
        p = packet(self.log, a, "communication")
        self.assertEqual(
            [x["text"] for x in p["messages"] if x["who"] == "user"][-1], "Third quarter."
        )
        self.assertNotIn("B18", str(p))
        counts = public_events(self.log.trace(a))
        self.assertNotIn("Third quarter.", str(counts))
        self.assertEqual([x["answer_words"] for x in counts if "answer_words" in x], [2])
        self.assertNotIn("SELECT 1", str(visible_turns(self.log, a)))
        self.assertIn("SELECT 1", str(visible_turns(self.log, a, complete=True)))
        self.assertNotIn("B18", str(public_events(self.log.trace(a), True)))

    def test_cannot_use_other_draft(self):
        aid = demo(self.log, row_for("published.haiku.plain-silent"))
        p = packet(self.log, aid, "fidelity")
        draft = [m["seq"] for m in p["messages"] if m["who"] == "source"][0]
        edit = p["messages"][-1]["seq"]
        with self.assertRaises(ValueError):
            cast(
                self.log,
                aid,
                "fidelity",
                3,
                [draft, edit],
                "human/a",
                "Wrong pair",
                ticket=p["ticket"],
            )
        with self.assertRaises(ValueError):
            census(self.log, [row_for("published.haiku.base")["run"]], "fixture", minimum=0)

    def test_scope_and_duplicates(self):
        path = self.path / "work"
        expected = roster(model="gemma", setting="dialogue", wave="P2", repeat=1)
        self.assertEqual(len(expected["runs"]), 45 * 28)
        private_write(path, expected)
        demo(self.log, row_for("published.haiku.base"))
        demo(self.log, row_for("dialogue.gemma.hinglish-silent"))
        demo(self.other, row_for("dialogue.gemma.hinglish"))
        out = self.path / "out"
        report = complete_batch(self.files, path, out, "fixture")
        self.assertEqual(report["excluded_other_cohorts"], 1)
        self.assertEqual(report["missing"], 45 * 28 - 2)
        self.assertFalse(report["review_complete"])
        self.assertEqual(report["required"], 2)
        self.assertEqual(len(list((out / "blind").glob("*.json"))), 5)
        self.assertNotIn("gemma", "".join(x.read_text() for x in (out / "blind").glob("*.json")))
        demo(self.other, row_for("dialogue.gemma.hinglish-silent"))
        with self.assertRaises(ValueError):
            complete_batch(self.files, path, self.path / "out2", "fixture")
        expected["runs"].pop()
        changed = self.path / "changed"
        private_write(changed, expected)
        with self.assertRaises(ValueError):
            checked_roster(changed)

    def test_score_index_alteration(self):
        a = demo(self.log, row_for("sql.haiku.base"))
        attach_metrics(self.log, a)
        b = self.path / "copy.db"
        self.log.backup(b)
        with sqlite3.connect(b) as db:
            db.execute("DROP TRIGGER lock_scores_UPDATE")
            db.execute("UPDATE scores SET version='wrong'")
        with Ledger(b, read_only=True) as dirty:
            with self.assertRaises(ValueError):
                dirty.quick_check()
            with self.assertRaises(ValueError):
                dirty.scores(a)

    def test_no_archive_attempt(self):
        with self.assertRaises(ValueError):
            Session(self.log, row_for("published.haiku.base"), Script(), "x", {}, lane="archive")


class Capacity(unittest.TestCase):
    def test_memory_and_disk(self):
        for d in P["resources"]:
            c = resource_check(d)
            self.assertGreaterEqual(d["ram"] - c["ram"], 56)
            self.assertLessEqual(c["cores"], 80)
            self.assertTrue(
                allow_start(d, 0, 0, 0, next_kind="car", free_ram=46, free_disk=520, scratch=20)
            )
            for ram, disk in [(45, 520), (80, 519)]:
                self.assertFalse(
                    allow_start(
                        d, 0, 0, 0, next_kind="car", free_ram=ram, free_disk=disk, scratch=20
                    )
                )
            n = c["carSlots"]
            self.assertFalse(
                allow_start(d, 0, n, n, next_kind="car", free_ram=100, free_disk=600, scratch=1)
            )
            self.assertFalse(
                allow_start(
                    d, d["code"], 0, 0, next_kind="code", free_ram=100, free_disk=600, scratch=1
                )
            )

    def test_scenarios(self):
        r = forecast()
        self.assertEqual(r["count"]["solver"], 94232)
        self.assertEqual(r["count"]["conditional"], 6624)
        self.assertEqual(r["slots"]["car"], 34)
        self.assertGreater(forecast(changes={"rpm": 10})["wall"], r["wall"])
        self.assertGreater(forecast(changes={"solverHit": 0, "hit": 0})["api"], r["api"])
        self.assertEqual(forecast(waves=["P1"])["needed"]["repository"], 0)
        self.assertGreater(forecast(workers=P["resources"][2:])["slotHours"]["car"], r["wall"])
        for opts in [
            dict(workers=[]),
            dict(waves=[]),
            dict(waves=["P4"]),
            dict(changes={"reserve": -1}),
            dict(changes={"hit": 1.4}),
            dict(changes={"rounds": True}),
        ]:
            with self.assertRaises(ValueError):
                forecast(**opts)
