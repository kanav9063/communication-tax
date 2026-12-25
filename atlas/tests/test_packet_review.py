"""Protect the report denominator, receipt checks and treatment of communication."""

import copy
import unittest

from comtax.plan import by_id
from evaluation.contrasts import contrast, requested, summary
from ops.packet_review import counts, record


def turn(i, n, sent=None):
    return [
        dict(seq=i, kind="draft", words=n),
        dict(
            seq=i + 1,
            kind="delivery",
            words=sent if sent is not None else n,
            edited=sent is not None,
        ),
    ]


def observed(value=1, events=None, restored=False):
    if events is None:
        events = turn(1, 10)
    run = by_id("published.haiku.base.001.1")
    fields, _ = counts(events, value, True)
    row = dict(
        run=run["run"],
        status="complete",
        attempt=1,
        head="head",
        outcome=value,
        events=events,
        scores=[dict(metric=k, value=v) for k, v in fields.items()],
    )
    return dict(record(row, run), restored=restored)


class PacketTests(unittest.TestCase):
    def test_overlong_draft_denominator(self):
        fields, detail = counts(turn(1, 30, 10) + turn(4, 24, 12) + turn(6, 4, 1), 1, True)
        self.assertEqual(detail["edited"], 3)
        self.assertEqual(detail["overlong_drafts"], 2)
        self.assertEqual(detail["repaired_drafts"], 1)
        self.assertEqual(fields["reply.repaired_cap"], 0.5)
        self.assertEqual(fields["reply.before_words"], 58)
        self.assertEqual(fields["ten.message"], 2 / 3)
        self.assertEqual(fields["ten.joint"], 0)
        self.assertEqual(fields["reply.ten_over"], 2)
        self.assertEqual(detail["words"], 23)

    def test_zero_messages_are_not_perfect_adherence(self):
        r = observed(1, [])
        self.assertEqual(r["score"], 1)
        self.assertIsNone(r["metrics"]["ten.all"])
        self.assertIsNone(r["metrics"]["ten.joint"])
        self.assertEqual(r["metrics"]["reply.available"], 0)

    def test_failure_has_no_native_grade_or_adherence(self):
        run = by_id("published.haiku.base.001.1")
        item = dict(status="failure", head="h", attempt=1, outcome=None)
        self.assertNotIn("metrics", record(item, run))
        self.assertRaises(ValueError, record, item | dict(outcome=0), run)

    def test_edit_is_not_a_second_solve(self):
        run = by_id("verified.haiku.cap10-silent.001.1")
        events = turn(1, 11, 5)
        measurements, _ = counts(events, None, False)
        item = dict(
            status="complete",
            head="h",
            attempt=1,
            outcome=None,
            events=events,
            scores=[dict(metric=k, value=v) for k, v in measurements.items()],
        )
        edit = record(item, run)
        self.assertIsNone(edit["metrics"]["ten.joint"])
        self.assertIsNone(edit["metrics"]["work.solver_tools"])
        self.assertEqual(edit["metrics"]["ten.all"], 1)
        self.assertRaises(ValueError, record, item | dict(outcome=1), run)
        self.assertRaises(ValueError, record, item | dict(scores=item["scores"] * 2), run)
        wrong = copy.deepcopy(item)
        wrong["scores"][0]["value"] = 2
        self.assertRaises(ValueError, record, wrong, run)

    def test_malformed_event_sequences_stop_review(self):
        x = turn(1, 4)
        for events in (
            list(reversed(x)),
            x[:1],
            x[1:],
            x * 2,
            [x[0], x[1] | dict(words=2)],
            turn(1, 0),
        ):
            self.assertRaises(ValueError, counts, events, 0, True)


class ComparisonTests(unittest.TestCase):
    @staticmethod
    def grid():
        return {(x, r) for x in ("a", "b", "c") for r in (1, 2)}

    def test_dropped_task_not_dropped_turn(self):
        grid = self.grid()
        left = {k: observed(1) for k in grid}
        right = {k: observed(int(k[0] == "a")) for k in grid}
        del right[("c", 2)]
        c = contrast(left, right, grid, draws=110)
        self.assertEqual((c["tasks"], c["planned"], c["pairs"]), (2, 3, 4))
        self.assertEqual((c["left"], c["right"], c["delta"]), (1, 0.5, -50))
        self.assertEqual(c["worse"], 2)
        self.assertAlmostEqual(c["missing_data_range_pp"][0], -200 / 3)
        self.assertEqual(c["missing_data_range_pp"][1], -50)
        self.assertRaises(ValueError, contrast, left, right, {("c", 2)})

    def test_recovery_and_message_sensitivity(self):
        grid = self.grid()
        left = {k: observed(1) for k in grid}
        right = {k: observed(1) for k in grid}
        right[("c", 2)] = observed(1, [])
        right[("b", 2)] = observed(0, restored=True)
        self.assertEqual(contrast(left, right, grid, draws=100)["tasks"], 3)
        alt = contrast(left, right, grid, draws=100, drop_restored=True)
        self.assertEqual((alt["tasks"], alt["delta"]), (2, 0))
        paired = contrast(left, right, grid, draws=100, endpoint="joint_ten")
        self.assertEqual(paired["tasks"], 2)
        self.assertEqual(paired["delta"], -25)
        self.assertAlmostEqual(paired["missing_data_range_pp"][1], -100 / 3)
        self.assertEqual(paired["missing_data_range_pp"][0], paired["missing_data_range_pp"][1])

    def test_closed_attempts_are_not_all_assigned(self):
        row = by_id("published.haiku.base.001.1")
        t = row["task"]
        side = summary(
            row | dict(n=154), {(t, 1): observed(0, []), (t, 2): observed(1, turn(2, 3))}
        )
        self.assertEqual(
            (side["complete"], side["planned"], side["outside_snapshot"]), (2, 308, 306)
        )
        self.assertEqual(side["native"], 0.5)
        self.assertEqual(side["joint_ten"], 1)
        self.assertEqual(side["joint_ten_range"], [1 / 308, 307 / 308])
        self.assertEqual(side["words_per_message_episode_mean"], 3)
        self.assertEqual(side["words_per_episode"], 1.5)
        self.assertEqual(side["no_delivery"], 1)

    def test_notice_and_editor_have_distinct_controls(self):
        arms = set("base spell cap10 cap10-silent cap10-told cap10-sham".split())
        requested_pairs = set(requested(arms))
        self.assertTrue({("base", arm) for arm in arms if arm != "base"} <= requested_pairs)
        self.assertIn(("cap10", "cap10-silent"), requested_pairs)
        self.assertIn(("cap10-silent", "cap10-told"), requested_pairs)
        self.assertIn(("cap10-sham", "cap10-told"), requested_pairs)
