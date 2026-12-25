"""An attempted transfer is not a replica until it has survived verification."""

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from ops.copies import EVIDENCE, accepted, check_file, member, prepare, verify


class CopyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.source = Path(self.dir.name) / "study"
        self.origin = self.source.parent / "index"
        self.backup = self.source.parent / "backup"
        self.run = "published.gemma.base.001.1"
        self.folder = self.source / "runs" / self.run
        self.folder.mkdir(parents=True)
        for f in EVIDENCE:
            (self.folder / f).write_text(json.dumps(dict(lane="study", run=self.run)))
        self.t = time.time() + 10

    def stage(self):
        out = prepare(self.source, self.origin, 2, 3, "one", now=self.t)
        self.assertEqual(out["attempts"], 1)
        self.manifest = self.origin / "one" / "manifest.json"
        shutil.copytree(self.source, self.backup)
        return out

    def test_recheck(self):
        info = self.stage()
        self.assertEqual({}, accepted(self.origin, 2))
        self.assertEqual(info, verify(self.backup, self.manifest, 2, 3, "one"))
        (self.manifest.parent / "accepted.json").write_text(json.dumps(info))
        self.assertEqual(len(EVIDENCE), len(accepted(self.origin, 2)))
        self.assertEqual(prepare(self.source, self.origin, 2, 3, "two", now=self.t)["files"], 0)
        with self.assertRaises(FileExistsError):
            prepare(self.source, self.origin, 2, 3, "two", now=self.t)

    def test_unfinished_not_acknowledged(self):
        self.stage()
        self.assertEqual(prepare(self.source, self.origin, 2, 3, "two", now=self.t)["attempts"], 1)
        self.assertEqual(
            prepare(self.source, self.origin, 2, 3, "three", now=self.t - 30)["attempts"], 0
        )

    def test_no_replay_or_substitution(self):
        self.stage()
        for args in [(2, 4, "one"), (2, 2, "one"), (2, 3, "two")]:
            with self.assertRaises(ValueError):
                verify(self.backup, self.manifest, *args)
        (self.backup / "runs" / self.run / "copy.sqlite").write_text("corrupted")
        with self.assertRaises(ValueError):
            verify(self.backup, self.manifest, 2, 3, "one")

    def test_only_sealed_evidence(self):
        with self.assertRaises(ValueError):
            member("runs/mine/run.sqlite")
        with self.assertRaises(ValueError):
            member("runs/../job.json")
        with self.assertRaises(ValueError):
            member("/etc/hosts")
        (self.folder.parent / "alias").symlink_to(self.folder)
        with self.assertRaises(ValueError):
            check_file(self.source, "runs/alias/job.json")

    def test_wrong_receipt(self):
        self.stage()
        (self.manifest.parent / "accepted.json").write_text("{}")
        with self.assertRaises(ValueError):
            accepted(self.origin, 2)

    def test_metadata(self):
        meta = self.source / "batches" / "one"
        meta.mkdir(parents=True)
        (meta / "order.json").write_text("[]")
        (meta / "decoy.txt").write_text("Do not copy")
        (meta / "status").mkdir()
        self.assertEqual(len(EVIDENCE) + 1, self.stage()["files"])
