"""Exercise failure boundaries against real SQLite files, never mock the database."""

import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from comtax.audit import inspect
from comtax.fixture import demo, row_for
from comtax.ledger import Ledger


class Storage(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "journal.db"
        self.log = Ledger(self.path)
        self.addCleanup(self.log.db.close)

    def test_crash_between_request_and_response(self):
        # This child exits abruptly after a durable append. No parent-owned process is touched.
        source = """import sys,os
from comtax.ledger import Ledger
from comtax.fixture import row_for
from comtax.routing import Session
from comtax.fixture import Script
log=Ledger(sys.argv[1])
s=Session(log,row_for('published.haiku.base'),Script(),"manual",{})
s.user("test")
s.emit("marker",why="about to dispatch")
os._exit(17)
"""
        proc = subprocess.run([sys.executable, "-B", "-c", source, str(self.path)], timeout=20)
        self.assertEqual(proc.returncode, 17)
        [(aid, seq, head, kind)] = self.log.interrupted()
        self.assertEqual(inspect(self.log, aid)["status"], "open")
        self.assertEqual((seq, kind), (2, "marker"))
        self.log.event(aid, "marker", why="late write")
        with self.assertRaises(ValueError):
            self.log.retire(aid, head, "offline", "operator")
        head = self.log.interrupted()[0][2]
        self.log.retire(aid, head, "test worker exited", "operator")
        self.assertFalse(self.log.interrupted())
        new = demo(
            self.log, row_for("published.haiku.base"), attempt=2, retry_reason="worker exited"
        )
        self.assertEqual(inspect(self.log, aid)["status"], "aborted")
        self.assertEqual(inspect(self.log, new)["status"], "complete")
        self.assertTrue(self.log.quick_check())

    def test_concurrent_unique_assignment(self):
        def contender(i):
            with Ledger(self.path) as ledger:
                try:
                    return ledger.start("fixture", "single", {"worker": i})
                except sqlite3.IntegrityError:
                    return None

        with ThreadPoolExecutor(12) as pool:
            claims = list(pool.map(contender, range(40)))
        self.assertEqual(sum(map(bool, claims)), 1)
        self.assertEqual(len(self.log.attempts()), 1)

    def test_many_writers(self):
        def add(i):
            with Ledger(self.path) as ledger:
                a = ledger.start("fixture", f"episode-{i}", {})
                for j in range(7):
                    ledger.event(a, "state", n=j, content="नमस्ते, is this correct?")
                ledger.event(a, "finish", outcome=0)
                ledger.add_score(
                    a, "human", "v1", 1, reviewer="fixture", rubric="example", evidence=[1]
                )

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(add, range(64)))
        snapshot = self.path.with_suffix(".backup")
        self.log.backup(snapshot)
        with Ledger(snapshot, read_only=True) as b:
            self.assertEqual(len(b.attempts()), 64)
            for a, *_ in b.attempts():
                self.assertEqual(len(b.trace(a)), 9)
                self.assertEqual(b.trace(a), self.log.trace(a))
                self.assertEqual(b.scores(a), self.log.scores(a))
        with self.assertRaises(FileExistsError):
            self.log.backup(snapshot)
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)

    def test_reject_missing_receipt_fields(self):
        for d in [
            {"authorization": "dummy"},
            {"outer": [{"cookie": "removed"}]},
            {"secret": "omitted"},
            {"thoughtSignature": "do not record"},
            {"raw": {"headers": {}}},
        ]:
            with self.assertRaises(ValueError):
                self.log.start("fixture", "example", d)
        self.assertEqual(self.log.attempts(), [])
        with self.assertRaises(ValueError):
            self.log.start("fixture", "test", {"score": float("nan")})
        self.assertEqual(self.log.attempts(), [])

    def test_no_overwrite(self):
        aid = demo(self.log, row_for("car.haiku.literal"))
        with self.assertRaises(ValueError):
            self.log.event(aid, "state", data=1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.log.db.execute("DELETE FROM events WHERE aid=?", (aid,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.log.db.execute("UPDATE attempts SET attempt=3")
        with self.assertRaises(ValueError):
            self.log.add_score(
                aid, "score", "1", 1, reviewer="fixture", rubric="x", evidence=[1000]
            )
        with self.assertRaises(ValueError):
            self.log.add_score(aid, "score", "1", float("inf"), reviewer="fixture", rubric="x")

    def test_detect_corrupt_copy(self):
        aid = demo(self.log, row_for("bank.haiku.base"))
        out = self.path.with_suffix(".testcopy")
        self.log.backup(out)
        # Simulate a bit flip on a disposable test copy.
        with sqlite3.connect(out) as db:
            db.execute("DROP TRIGGER lock_events_UPDATE")
            db.execute("UPDATE events SET data=x'04' WHERE seq=2")
        with Ledger(out, read_only=True) as broken:
            self.assertEqual(inspect(broken, aid)["status"], "quarantined")
        self.assertEqual(inspect(self.log, aid)["status"], "complete")

    def test_content_links_and_private_modes(self):
        aid = self.log.start("fixture", "unicode", {})
        key = self.log.artifact(aid, "message", "हिन्दी and English\n")
        k2 = self.log.artifact(aid, "same", "हिन्दी and English\n")
        self.assertEqual(key, k2)
        self.assertEqual(self.log.fetch(key), "हिन्दी and English\n")
        self.assertEqual(self.log.db.execute("SELECT count(*) FROM artifacts").fetchone()[0], 1)
        link = self.path.parent / "link"
        link.symlink_to(self.path)
        with self.assertRaises(PermissionError):
            Ledger(link)
        wrong = self.path.parent / "readable"
        wrong.write_bytes(b"")
        wrong.chmod(0o644)
        with self.assertRaises(PermissionError):
            Ledger(wrong)

    def test_recovery_needs_review(self):
        aid = self.log.start("fixture", "bad", {})
        self.log.event(aid, "failure", phase="editor", code="malformed", retryable=False)
        with self.assertRaises(ValueError):
            self.log.start("fixture", "bad", {"retry_reason": "again"}, 2)
        self.log.start(
            "fixture", "bad", {"retry_reason": "fixed adapter", "retry_review": "documented"}, 2
        )
