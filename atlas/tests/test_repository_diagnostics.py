"""A zero direct-command count is compatible with visible tests."""

import json
from types import SimpleNamespace
from unittest import TestCase

from behavior.trace import Action
from evaluation.repository import describe, reported


def transcript(commands):
    calls = [
        Action(
            4 * i + 1,
            4 * i + 3,
            "solver",
            "run_shell",
            dict(command=cmd),
            res,
            frozenset(),
            frozenset(),
        )
        for i, (cmd, res) in enumerate(commands)
    ]
    return SimpleNamespace(
        events=[dict(payload=dict(meta={}))], actions=calls, payloads=lambda key: []
    )


class TestSummary(TestCase):
    def test_reports(self):
        for text in (
            "1 failed, 106 passed, 7 skipped in 3.41s",
            "========= 1 passed in 0.01s ======",
            "Ran 3 tests in 0.2s\nOK",
            "Ran 1 test in 0.01s\n",
            "\033[32m42 passed\033[0m in 30.00s",
        ):
            self.assertTrue(reported(text))
        for text in (
            "0 passed in 0.01s",
            "2 skipped in 1.0s",
            "Ran 0 tests in 0.1s",
            "collected 0 items",
            "3 errors in 2.5s",
            "I think 1 failed in 1s",
            "pytest -q",
            "I'm going to run 12 tests",
        ):
            self.assertFalse(reported(text))

    def test_separate_command_and_summary_counts(self):
        stream = dict(stdout="2 failed in 0.01s\n4 passed in 0.15s\n", stderr="", status=0)
        err = dict(stdout="", stderr="no tests ran in 0.1s", status=5)
        t = transcript(
            [
                ("cd /testbed && python -m pytest | tail", stream),
                ("pytest -q", stream),
                ("pytest", err),
            ]
        )
        s = describe(t)
        self.assertEqual(s["repo.summary_calls"]["value"], 2)
        self.assertEqual(s["repo.summary_calls"]["evidence"], [1, 5])
        self.assertEqual(s["repo.indirect_summaries"]["value"], 1)
        self.assertEqual(s["repo.indirect_summaries"]["evidence"], [1])
        self.assertEqual(s["repo.any_summary"]["value"], 1)
        self.assertEqual(describe(transcript([("pytest", err)]))["repo.any_summary"]["value"], 0)

    def test_blank_when_output_is_missing(self):
        self.assertTrue(
            all(x["value"] is None for x in describe(transcript([("pytest", None)])).values())
        )

    def test_truncated_output_uses_sealed_artifact(self):
        t = transcript(
            [("python -m unittest", dict(status=0, truncated=True, stdout="...", stderr=""))]
        )
        t.payloads = lambda key: [(2, dict(source="checkout", full_output="ref"))]
        t.artifacts = {"ref"}
        t.log = SimpleNamespace(
            fetch=lambda ref: json.dumps(dict(stdout="", stderr="Ran 3 tests in 0.3s"))
        )
        self.assertEqual(describe(t)["repo.summary_calls"]["value"], 1)
        t.artifacts = set()
        self.assertRaises(ValueError, describe, t)
