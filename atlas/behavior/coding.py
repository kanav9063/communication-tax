"""Recognize explicit, attributable test runs. Missing test evidence stays missing."""

import json
import re

from comtax.activity import explicit_test
from comtax.plan import require

from .trace import count, score

LABELS = {
    "repo.edit_steps": "Calls changing the tracked diff or the set of new file paths. Changes to the content of an already untracked path may be invisible.",
    "repo.tests_before_edit": "Direct test commands ending before the first observed edit. Null without an edit or a complete sequence of file observations.",
    "repo.tests_after_edit": "Direct test commands after the last observed edit. Null without an edit or complete file observations.",
    "repo.reported_tests": "Sum of recognized pytest pass/fail counts or unittest run counts across directly identified test commands. Includes reruns. Null if any direct test lacks a supported summary or if no direct tests were recognized.",
    "repo.reported_runs": "Direct test commands with a recognizable runner summary reporting a positive test count. Does not include collection-only calls.",
    "repo.tested_final": "At least one direct test with a positive recognized test count ran on an unchanged tracked diff matching the submitted checkout after an edit. Null with untracked paths, incomplete snapshots, or no edit. Independent grading uses different tests.",
    "repo.reran_failed_command": "An identical test command with a nonzero status and recognized positive test count before the first edit was run with a recognized positive count after the last edit. Null without such a prior command or edit.",
    "repo.dialogue_before_edit": "Observed developer reply after a delivered message and before the first edit. Null without an edit. The exchange may or may not clarify the task.",
}

ANSI = re.compile(r"\x1b\[[0-9;]*m")
UNIT = re.compile(r"^Ran ([0-9]+) tests? in [\d.]+s\s*$", re.M)
PYTEST = re.compile(
    r"^(?:=+\s*)?((?:\d+ (?:passed|failed|skipped|errors?|warnings?|deselected|xpassed|xfailed|rerun)(?:, )?)+) in [\d.]+s(?: \([\d:]+\))?(?:\s*=+)?\s*$",
    re.M,
)


def observed_tests(stdout, stderr):
    """Report only one unambiguous Python summary. Never count collection as execution."""
    text = ANSI.sub("", stdout + "\n" + stderr).replace("\r", "\n")
    counts = list(map(int, UNIT.findall(text)))
    for summary in PYTEST.findall(text):
        counts.append(sum(int(n) for n in re.findall(r"(\d+) (?:passed|failed)\b", summary)))
    return counts[0] if len(counts) == 1 else None


def summary(t, a, diagnostics):
    result = a.result
    if not isinstance(result, dict) or type(result.get("status")) is not int:
        return None
    if result.get("truncated"):
        [ref] = [
            p["full_output"]
            for i, p in diagnostics
            if a.pos < i < a.end and p["source"] == "checkout"
        ]
        require(ref in t.artifacts, "Full test output missing")
        result = json.loads(t.log.fetch(ref))
    return observed_tests(result["stdout"], result["stderr"])


def describe(t):
    reports = t.payloads("diagnostic")
    calls = [a for a in t.actions if a.name == "run_shell"]
    tests = [a for a in calls if explicit_test(a.args.get("command"))]
    counts = {a.pos: summary(t, a, reports) for a in tests}
    observed = [a for a in tests if counts[a.pos]]
    complete = bool(tests) and all(x is not None for x in counts.values())
    result = {
        k: score(None, [])
        for k in LABELS
        if k != "repo.dialogue_before_edit" or t.row["setting"] == "dialogue"
    }
    if t.events[0]["payload"]["meta"].get("identity", {}).get("image") == "scripted":
        return result
    result["repo.reported_tests"] = score(
        sum(counts.values()) if complete else None, tests, known=len(observed), commands=len(tests)
    )
    result["repo.reported_runs"] = count(observed)
    finals = [p["files"] for _, p in reports if p["source"] == "checkout_final"]
    snapshots = [(i, p) for i, p in reports if p["source"] == "checkout_change"]
    if len(finals) != 1 or len(snapshots) != len(calls) or not finals[0]["available"]:
        return result
    edits = []
    previous = None
    for a, (pos, p) in zip(calls, snapshots, strict=True):
        require(a.pos < pos < a.end, "Snapshot belongs to another command")
        if not p["before"]["available"] or not p["after"]["available"]:
            return result
        if previous is not None and previous != p["before"]:
            return result
        if p["before"] != p["after"]:
            edits.append(a)
        previous = p["after"]
    if previous is not None and previous != finals[0]:
        return result
    result["repo.edit_steps"] = count(edits)
    if not edits:
        return result
    first, last = edits[0], edits[-1]
    before = [a for a in tests if a.end < first.pos]
    after = [a for a in tests if a.pos > last.end]
    result["repo.tests_before_edit"] = score(len(before), before + [first])
    result["repo.tests_after_edit"] = score(len(after), after + [last])
    recorded = [a for a in after if counts[a.pos]]
    if not finals[0]["untracked"] and finals[0]["tracked_dirty"]:
        result["repo.tested_final"] = score(int(bool(recorded)), [last] + recorded)
    failing = [a for a in before if counts[a.pos] and a.result["status"] != 0]
    if failing:
        reruns = [a for a in recorded if any(a.args == f.args for f in failing)]
        result["repo.reran_failed_command"] = score(int(bool(reruns)), failing + [last] + reruns)
    if t.row["setting"] == "dialogue":
        replies = [
            n for n in t.indices("user") if n < first.pos and any(i < n for i in t.delivered)
        ]
        result["repo.dialogue_before_edit"] = score(int(bool(replies)), replies + [first])
    return result
