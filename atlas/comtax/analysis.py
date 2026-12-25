"""Paired task-level estimands. A repeat is not an independent new task."""

import math
import random
from collections import Counter, defaultdict
from statistics import mean

from .plan import require


def paired(left, right, replicates=10000, seed=20261225, expected=None):
    """Maps keyed by (task, repeat). Return second minus first in percentage points.
    Complete task clusters only. Expose incomplete coverage, never impute failure.
    """
    require(replicates >= 100, "Too few resamples")
    target = set(expected) if expected is not None else set(left) | set(right)
    require(set(left) <= target and set(right) <= target, "Unexpected unit in contrast")
    grouped = defaultdict(list)
    for task, rep in sorted(target):
        grouped[task].append(rep)
    gaps = []
    diffs = []
    counts = Counter()
    wins = losses = 0
    for task, reps in grouped.items():
        keys = [(task, r) for r in reps]
        if any(left.get(k) is None or right.get(k) is None for k in keys):
            gaps.append(task)
            continue
        require(
            all(
                type(side[k]) in (float, int) and 0 <= side[k] <= 1
                for side in (left, right)
                for k in keys
            ),
            "Expected scores in [0,1]",
        )
        numbers = [right[k] - left[k] for k in keys]
        diffs.append(mean(numbers))
        wins += sum(d > 0 for d in numbers)
        losses += sum(d < 0 for d in numbers)
        counts["pairs"] += len(keys)
    base = dict(
        tasks=len(diffs),
        planned=len(grouped),
        missing=len(gaps),
        pairs=counts["pairs"],
        better=wins,
        worse=losses,
        same=counts["pairs"] - wins - losses,
    )
    if not diffs:
        return dict(base, delta=None, lo=None, hi=None)
    avg = 100 * mean(diffs)
    if len(diffs) == 1:
        return dict(base, delta=round(avg, 3), lo=None, hi=None)
    gen = random.Random(seed)
    n = len(diffs)
    samples = sorted(100 * sum(gen.choices(diffs, k=n)) / n for _ in range(replicates))

    def quantile(q):
        pos = (replicates - 1) * q
        a = math.floor(pos)
        return round(samples[a] + (pos - a) * (samples[a + 1] - samples[a]), 3)

    return dict(
        base,
        delta=round(avg, 3),
        lo=quantile(0.025),
        hi=quantile(0.975),
        resamples=replicates,
        seed=seed,
    )


def compliance(messages, maximum=10):
    """Official counting unit is a nonempty whitespace-delimited word.
    Eligibility is defined only by delivered model messages, excluding the fixed opener.
    """
    require(type(maximum) is int and maximum >= 1, "Bad limit")
    sizes = [len(x.split()) for x in messages]
    return by_lengths(sizes, maximum)


def by_lengths(sizes, maximum=10):
    require(all(type(x) is int and x >= 0 for x in sizes), "Bad word count")
    good = sum(0 < n <= maximum for n in sizes)
    return dict(
        eligible=len(sizes),
        words=sum(sizes),
        within=good,
        empty=sizes.count(0),
        max=max(sizes, default=None),
        fraction=good / len(sizes) if sizes else None,
        every=int(good == len(sizes)) if sizes else None,
    )


def attach_metrics(log, aid):
    """Add a reproducible descriptive score without touching the native grade or transcript."""
    events = log.trace(aid)
    require(events[-1]["kind"] == "finish", "Only completed runs can be scored")
    messages = [r for r in events if r["kind"] == "delivery"]
    c = compliance([r["payload"]["text"] for r in messages])
    outcome = events[-1]["payload"]["outcome"]
    joint = c["every"] * outcome if c["every"] is not None and outcome is not None else None
    before = {(s["metric"], s["version"], s["reviewer"]): s for s in log.scores(aid)}
    ids = []
    for metric, val, rule in (
        (
            "ten.message",
            c["fraction"],
            "Fraction of delivered model messages with 1 through 10 whitespace-separated words.",
        ),
        (
            "ten.all",
            c["every"],
            "Every delivered model message has 1 through 10 whitespace-separated words.",
        ),
        (
            "ten.joint",
            joint,
            "Native score times ten.all. Null when no message or no independent task outcome.",
        ),
    ):
        key = (metric, "1", "deterministic")
        if key in before:
            require(
                before[key]["value"] == val and before[key]["rubric"] == rule,
                "Score changed without a new version",
            )
            ids.append(before[key]["id"])
        else:
            ids.append(
                log.add_score(
                    aid,
                    metric,
                    "1",
                    val,
                    reviewer="deterministic",
                    rubric=rule,
                    evidence=[m["seq"] for m in messages],
                    details=c,
                )
            )
    return ids
