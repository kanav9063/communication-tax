import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from align_verified import pin_only
from comtax.checkout import Config
from ops.repo_pilot import Fixture, command
from prepare_testbed import ENV_BIN, check_shell, verify_source


class EnvironmentTests(TestCase):
    def test_aligned_dependency_is_the_only_allowed_difference(self):
        original = 'name = "pkg"\nrequires = ["setuptools", "other"]\n'
        changed = original.replace("setuptools", "setuptools==68.0.0")
        pin_only(original, changed)
        for wrong in (
            original,
            changed + " ",
            changed.replace("pkg", "new"),
            changed.replace("68", "66"),
        ):
            with self.assertRaises(ValueError):
                pin_only(original, wrong)
        with self.assertRaises(ValueError):
            pin_only(original + original, changed + changed)

    def test_shell_must_find_the_expected_programs(self):
        py = ENV_BIN + "/python"

        def fake(binary, runner):
            return SimpleNamespace(
                checked=lambda *args, **kwargs: "\n".join([binary, runner, py, "3.9.20", "7.4.0"])
            )

        self.assertEqual(
            check_shell(fake(py, ENV_BIN + "/pytest"), activate=True)["pytest"], "7.4.0"
        )
        self.assertEqual(
            check_shell(fake(py, "bin/test"), activate=False, runner="sympy")["python"], "3.9.20"
        )
        self.assertEqual(
            check_shell(fake(py, "tests/runtests.py"), activate=True, runner="django")["django"],
            "7.4.0",
        )
        with self.assertRaises(ValueError):
            check_shell(fake(py, ENV_BIN + "/pytest"), activate=True, runner="django")
        for p in (fake("/usr/bin/python", ENV_BIN + "/pytest"), fake(py, "/usr/bin/pytest")):
            with self.assertRaises(ValueError):
                check_shell(p, activate=False)
        with self.assertRaises(ValueError):
            check_shell(fake(py, "bin/test"), activate=False, runner="other")

    def test_pinned_source_belongs_to_this_task(self):
        cfg = Config("sha256:" + "a" * 64, "codex-check", 42, "/testbed", "1000:1000")
        info = dict(
            tag="codex-check-first:local",
            version="ownership-v1",
            setting="verified",
            user=cfg.user,
            workdir=cfg.workdir,
            prepared=cfg.image,
        )
        verify_source(cfg, info)
        for changes in (
            {"prepared": "sha256:" + "b" * 64},
            {"user": "0:0"},
            {"tag": "other:local"},
            {"setting": "pro"},
            {"version": "unknown"},
        ):
            with self.assertRaises(ValueError):
                verify_source(cfg, {**info, **changes})

    def test_command_runs_in_clean_environment(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, {"EXAMPLE_PARENT_VALUE": "do-not-inherit"}),
        ):
            p = Path(d)
            args = command(p, p, p, p, 100, [p])
            self.assertIn("env", args)
            self.assertEqual(args[args.index("env") + 1], "-i")
            self.assertFalse(
                any("EXAMPLE_PARENT_VALUE" in a or "do-not-inherit" in a for a in args)
            )
            self.assertEqual(args[-1], "100")
            self.assertIn("ops.repo_controller", args)
            self.assertNotIn(json.dumps(os.environ.get("EXAMPLE_PARENT_VALUE")), args)

    def test_same_command_precedes_and_follows_the_synthetic_edit(self):
        fx = Fixture({"setting": "dialogue", "arm": "cap10-silent"}, test_loop=True)
        calls = [x[0] for x in fx.actions if isinstance(x, list)]
        self.assertEqual(calls[-1]["name"], "finish_work")
        self.assertEqual(calls[2]["arguments"], calls[4]["arguments"])
        self.assertNotEqual(calls[2]["arguments"], calls[3]["arguments"])
