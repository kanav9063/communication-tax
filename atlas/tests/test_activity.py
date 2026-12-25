import unittest

from comtax.activity import describe, explicit_test
from comtax.fixture import row_for


def trace(s, events, arm="base", **meta):
    row = row_for(s + ".gemma." + arm)
    entries = [("start", dict(meta=dict(assignment=row, **meta))), *events, ("finish", {})]
    return [dict(seq=n, kind=k, payload=v) for n, (k, v) in enumerate(entries)]


def action(tool, actor="solver", idx="one", **kwargs):
    return ("tool_call", dict(name=tool, actor=actor, dispatched=kwargs, tool_id=idx))


def result(tool, data, idx="one"):
    return ("tool_result", dict(name=tool, actor="solver", result=data, tool_id=idx))


class Activity(unittest.TestCase):
    def test_telecom_actor(self):
        metrics = describe(
            trace(
                "published",
                [
                    action("run_speed_test"),
                    action("run_speed_test", "user"),
                    action("check_apn_settings", "user"),
                    action("get_details_by_id", id="D3"),
                    action("get_details_by_id", id="L2"),
                    action("get_details_by_id", id="L2"),
                    action("transfer_to_human_agents"),
                    ("native", dict(error=True)),
                ],
            )
        )
        self.assertEqual(metrics["phone.speed_tests"]["evidence"], [2])
        self.assertEqual(metrics["phone.status_reads"]["value"], 2)
        self.assertEqual(metrics["phone.record_lookups"]["value"], 3)
        self.assertEqual(metrics["phone.line_ids"]["value"], 1)
        self.assertEqual(metrics["phone.handoff"]["value"], 1)
        self.assertEqual(metrics["tau.execution_errors"]["evidence"], [8])

    def test_banking_counts(self):
        values = describe(
            trace(
                "bank",
                [action("KB_search", query=q) for q in ["A ", " A", "a", None, ""]]
                + [action("grep"), action("KB_search", "user", query="B")],
            )
        )
        self.assertEqual(values["bank.search"]["value"], 5)
        self.assertEqual(values["bank.distinct_search"]["value"], 2)
        self.assertEqual(values["bank.grep"]["evidence"], [6])

    def test_repeated_and_capped(self):
        probes = [action("explore_sql", sql=x) for x in ["SELECT 1", "SELECT 1 ", "SELECT 2"]]
        probes.extend(
            [result("explore_sql", "Error: failure"), action("submit_sql", sql="SELECT 3")]
        )
        judges = [
            ("judge", dict(source="hil", matched=m, capped=c))
            for m, c in [("a", False), ("a", False), ("b", True), (None, False)]
        ]
        stats = describe(trace("hil", probes + judges))
        for k, n in {
            "explorations": 3,
            "distinct_queries": 2,
            "accepted_facts": 1,
            "unmatched_questions": 1,
            "capped_questions": 1,
            "exploration_errors": 1,
        }.items():
            self.assertEqual(stats["sql." + k]["value"], n)
        self.assertEqual(describe(trace("sql", [], "cap10-silent")), {})

    def test_car(self):
        stats = describe(
            trace(
                "car",
                [
                    action("get_routes"),
                    action("set_route"),
                    ("judge", dict(source="car", passed=False)),
                ],
            )
        )
        self.assertEqual(stats["car.route_requests"]["value"], 1)
        self.assertEqual(stats["car.policy_rejections"]["evidence"], [3])

    def test_shell_recognition(self):
        for cmd in (
            "/venv/bin/pytest -q",
            "python3.11 -m pytest",
            "npm test",
            "pnpm run test",
            "cargo test",
            "go test ./...",
            "python -m unittest discover",
        ):
            self.assertTrue(explicit_test(cmd), cmd)
        for cmd in (
            "echo pytest",
            "cat test.py",
            "pytest --help",
            "echo hello && pytest",
            "python -c 'import pytest'",
            "pytest --collect-only",
            "pytest || true",
            "cd repo\npytest",
            "echo '",
            "pytest | head",
            "git grep pytest",
            "",
            None,
            "$CMD pytest",
        ):
            self.assertFalse(explicit_test(cmd), cmd)
        events = [
            action("run_shell", command="pytest"),
            result("run_shell", {"status": 1}),
            action("run_shell", idx="two", command="cat tests"),
            result("run_shell", {"status": 0}, "two"),
            ("artifact", dict(label="patch", bytes=95)),
            ("delivery", dict(stage="intermediate")),
        ]
        stats = describe(trace("dialogue", events))
        self.assertEqual(stats["repo.nonzero_test_commands"]["evidence"], [1, 2])
        self.assertEqual(stats["repo.test_commands"]["value"], 1)
        self.assertEqual(stats["repo.shell_calls"]["value"], 2)
        self.assertEqual(stats["repo.patch_bytes"]["value"], 95)
        self.assertEqual(stats["repo.deliveries"]["value"], 1)
        self.assertIsNone(
            describe(trace("verified", [], identity={"image": "scripted"}))["repo.shell_calls"][
                "value"
            ]
        )
