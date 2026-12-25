"""The task, relay and scoring path must be independent of host allocation."""

from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ops.worker import worker_command, worker_limits


class ResourceTests(TestCase):
    def test_scope(self):
        self.assertEqual(worker_limits("car"), (2, 10))
        for group in ("tau", "sql"):
            self.assertEqual(worker_limits(group), (2, 4))
        self.assertEqual(worker_limits("tau", "tau-1x2"), (1, 2))
        for group in ("car", "sql", "repo"):
            self.assertRaises(ValueError, worker_limits, group, "tau-1x2")
        for bad in (None, {}, "smaller", 1, "tau-1x2 "):
            self.assertRaises(ValueError, worker_limits, "tau", bad)

    @patch("ops.worker.os.getgid", return_value=1001)
    @patch("ops.worker.os.getuid", return_value=1001)
    def test_command_changes_only_cpu_and_memory(self, _uid, _gid):
        with TemporaryDirectory() as d:
            paths = [Path(d) / p for p in ("in", "out")]
            for p in paths:
                p.mkdir()
            opt = Namespace(
                native=paths[0],
                output=paths[1],
                style=None,
                image="sha256:" + "d" * 64,
                name="codex-example-1",
            )
            standard = worker_command(opt, "tau")
            opt.resource_profile = "tau-1x2"
            compact = worker_command(opt, "tau")
            self.assertEqual(len(standard), len(compact))
            self.assertEqual(
                [(a, b) for a, b in zip(standard, compact, strict=True) if a != b],
                [("2", "1"), ("4g", "2g")],
            )
            self.assertEqual(compact[compact.index("--network") + 1], "none")
            self.assertEqual(compact[compact.index("--cpus") + 1], "1")
            self.assertEqual(compact[compact.index("--memory") + 1], "2g")
