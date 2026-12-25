"""Exercise every category of missing checkout evidence without running a shell."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from behavior.trace import Action
from evaluation.checkout_evidence import compare


def snapshot(n=0, new=0):
    return dict(
        available=True, tracked=str(n), tracked_dirty=bool(n), new_paths=str(new), untracked=new
    )


def trial(states, missing=False):
    actions = []
    reports = []
    for i, (left, right) in enumerate(zip(states, states[1:])):
        pos = 4 * i + 1
        output = dict(status=0, stdout="2 passed in 1.0s", stderr="")
        actions.append(
            Action(
                pos,
                pos + 2,
                "solver",
                "run_shell",
                dict(command="pytest -q | tail"),
                None if missing else output,
                frozenset(),
                frozenset(),
            )
        )
        reports.append((pos + 1, dict(source="checkout_change", before=left, after=right)))
    reports.append((80, dict(source="checkout_final", files=states[-1])))
    pairs = dict(diagnostic=reports, artifact=[(90, dict(label="patch"))])
    events = [dict(payload=dict(meta={})), dict(kind="finish", hash="head")]
    return SimpleNamespace(
        events=events,
        row=dict(method="solver", setting="dialogue"),
        actions=actions,
        reports=reports,
        payloads=lambda k: pairs[k],
    )


def review(t):
    with patch("evaluation.checkout_evidence.Trace", return_value=t):
        return compare(None, t.events)


class TestTiming(TestCase):
    def test_shell_that_also_edits_is_separate(self):
        a, b, c = snapshot(), snapshot(1), snapshot(2)
        t = trial([a, a, b, b, c, c])
        r = review(t)
        self.assertEqual(r["before"], [1])
        self.assertEqual(r["edits"], [5, 13])
        self.assertEqual(r["during"], [5, 9, 13])
        self.assertEqual(r["after"], [17])
        self.assertEqual(r["final_tracked"], [17])
        self.assertEqual(r["reason"], "assessable")

    def test_empty_diff_and_untracked(self):
        a, b = snapshot(), snapshot(1)
        for states, label in (
            ([a, a], "no_observed_change"),
            ([a, b, a], "clean_final"),
            ([a, snapshot(1, 1)], "untracked_paths"),
        ):
            r = review(trial(states))
            self.assertEqual(r["reason"], label)
            self.assertIsNone(r["final_tracked"])

    def test_gaps_are_not_zeros(self):
        a, b = snapshot(), snapshot(1)
        for i in (0, 1):
            t = trial([a, b, b])
            t.reports.pop(i)
            self.assertEqual(review(t)["reason"], "missing_snapshot")
            self.assertIsNone(review(t)["edits"])
        t = trial([a, b, b])
        t.reports[1][1]["before"] = a
        self.assertEqual(review(t)["reason"], "discontinuity")
        t = trial([a, b, b])
        t.reports[-1][1]["files"] = a
        self.assertEqual(review(t)["reason"], "discontinuity")
        self.assertEqual(review(trial([a, b], True))["reason"], "missing_shell_output")
        self.assertEqual(review(trial([a, dict(available=False)]))["reason"], "missing_final")

    def test_scope_and_order(self):
        t = trial([snapshot(), snapshot(1)])
        self.assertEqual(review(t)["final_tracked"], [])
        t.row["method"] = "conditional"
        self.assertRaises(ValueError, review, t)
        t.row["method"] = "solver"
        t.reports[0] = (4, t.reports[0][1])
        self.assertRaises(ValueError, review, t)
        t.events[-1]["kind"] = "failure"
        self.assertRaises(ValueError, review, t)
