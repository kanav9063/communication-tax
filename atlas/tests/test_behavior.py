"""Small negative controls for the meaning, timing and denominators of the measures."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from behavior import coding, interaction, tau
from behavior.trace import Action
from comtax.plan import by_id
from study import select


def call(pos, name, actor="solver", result="", changed=False):
    a = Action(pos, pos + 1, actor, name, {}, result, {name}, set(), False)
    a.state = {"changed": ["account"] if changed else []}
    return a


def trace(actions, **kw):
    return SimpleNamespace(actions=actions, has_states=lambda: True, **kw)


def hit(*ids):
    return "\n".join(
        f"{i}. Test\n   ID: {k}\n   Score: 0.1234\n   Content: policy\n"
        for i, k in enumerate(ids, 1)
    )


class BehaviorTest(unittest.TestCase):
    def test_document_progress_before_actual_change(self):
        t = trace(
            [
                call(1, "KB_search", result=hit("doc_a", "doc_x")),
                call(4, "grep", result=hit("doc_x", "doc_a")),
                call(7, "submit", "user", changed=True),
                call(9, "KB_search", result=hit("doc_b")),
            ],
            reference={"required_documents": ["doc_a", "doc_b"]},
        )
        d = tau.bank(t)
        self.assertEqual(d["bank.document_coverage"]["value"], 1)
        self.assertEqual(d["bank.before_change"]["value"], 0.5)
        self.assertEqual(d["bank.new_evidence_searches"]["evidence"], [1, 9])
        self.assertEqual(d["bank.duplicate_results"]["value"], 1)
        self.assertEqual(d["bank.returned_documents"]["value"], 3)
        with self.assertRaises(ValueError):
            tau.document_ids("unrecognized")
        self.assertEqual(tau.document_ids("No relevant documents found."), [])

    def test_no_opportunity_is_missing_not_failure(self):
        t = trace([], reference={"required_documents": ["doc_a"]})
        self.assertIsNone(tau.bank(t)["bank.before_change"]["value"])
        self.assertEqual(tau.bank(t)["bank.document_coverage"]["value"], 0)
        self.assertIsNone(tau.phone(t)["phone.retested"]["value"])

    def test_actor_changes_require_an_intervening_message(self):
        bad = call(1, "reboot_device")
        bad.error = True
        bad.offered = set()
        bad.other = {bad.name}
        t = trace([bad, call(6, bad.name, "user")], delivered=[], reference=None)
        self.assertEqual(tau.common(t)["tau.cross_role"]["value"], 1)
        self.assertEqual(tau.common(t)["tau.same_tool_later"]["value"], 0)
        t.delivered.append(3)
        self.assertEqual(tau.common(t)["tau.same_tool_later"]["evidence"], [1, 3, 6])

    def test_retest_must_follow_the_last_change(self):
        t = trace(
            [call(1, "can_send_mms", "user"), call(4, "toggle_wifi_calling", "user", changed=True)],
            reference={
                "evaluation_criteria": {"env_assertions": [{"func_name": "assert_can_send_mms"}]}
            },
        )
        self.assertEqual(tau.phone(t)["phone.retested"]["value"], 0)
        t.actions.append(call(7, "can_send_mms", "user"))
        self.assertEqual(tau.phone(t)["phone.retested"]["value"], 1)

    def test_sql_error_is_not_a_completed_check(self):
        t = trace(
            [
                call(1, "explore_sql", result="Error: unknown field"),
                call(5, "explore_sql", result=dict(rows=[], truncated=True)),
                call(8, "submit_sql", result="Submission recorded. Done."),
            ],
            row={"setting": "sql"},
        )
        for a in t.actions:
            a.args = {"sql": "SELECT 1"}
        d = interaction.sql(t)
        self.assertEqual(d["sql.success_after_error"]["value"], 1)
        self.assertEqual(d["sql.checked_submission"]["value"], 0)
        self.assertEqual(d["sql.repeated_queries"]["value"], 1)

    def test_summary_counts_and_opportunities(self):
        self.assertEqual(coding.observed_tests("== 12 passed, 4 skipped in 0.25s ==", ""), 12)
        self.assertEqual(coding.observed_tests("", "Ran 45 tests in 2.420s\nOK"), 45)
        self.assertIsNone(coding.observed_tests("100 tests collected in 0.11s", ""))
        self.assertIsNone(coding.observed_tests("RUN passed", ""))
        self.assertIsNone(coding.observed_tests("2 passed in 4.1s", "Ran 1 test in 0.1s"))

    def test_reversion_is_distinct_from_a_noop(self):
        t = trace(
            [call(1, "read"), call(4, "set"), call(9, "undo")],
            delivered=[7],
            payloads=lambda kind: [(a.pos, dict(source="car_tool", errors=0)) for a in t.actions],
        )
        for a, b, c in zip(t.actions, "112", "121"):
            a.state = {"before": {"car": b}, "after": {"car": c}}
        d = interaction.car(t)
        self.assertEqual(d["car.changes"]["value"], 2)
        self.assertEqual(d["car.reversions"]["value"], 1)
        self.assertEqual(d["car.reply_before_change"]["value"], 0)

    @patch("study.worker_for", return_value=2)
    def test_blocks_are_not_individual_prompt_rows(self, _):
        rows = [by_id(f"published.gemma.{a}.{i:03d}.1") for i in (3, 5) for a in ("base", "cap10")]
        opts = dict(
            setting="published", model="gemma", wave="P0", worker=2, repeat=1, offset=0, blocks=2
        )
        self.assertEqual(select(rows, **opts), rows)
        with self.assertRaises(ValueError):
            select(rows[:-1], **opts)
        with self.assertRaises(ValueError):
            select(rows + rows[:1], **opts)
