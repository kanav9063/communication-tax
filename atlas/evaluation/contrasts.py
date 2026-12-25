"""Make a lossless account of coverage before estimating task-level contrasts.

Inputs are independently audited assignment packets. Only completed solver episodes get task scores.
Use the same paired denominator on both sides of each reported difference.
"""

import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from comtax.analysis import paired
from comtax.plan import STUDY, TASKS, by_id, cells, require
from comtax.site import plan_hash
from ops.intake import active


def divide(a, b):
    return a / b if b else None


def average(xs):
    values = [x for x in xs if x is not None]
    return mean(values) if values else None


def pool(paths):
    """Make an exact union. A later snapshot cannot silently replace an earlier row."""
    index = {}
    totals = Counter()
    for file in sorted(paths):
        shard = json.loads(Path(file).read_bytes())
        require(shard["plan"] == plan_hash(), "Plan mismatch")
        counts = Counter()
        for name, item in shard["rows"].items():
            assignment = by_id(name)
            require(
                name not in index and active(assignment) == item["active"],
                "Duplicate or retired mismatch",
            )
            require(item["status"] in {"complete", "failure", "aborted"}, "Invalid seal")
            counts["all"] += 1
            counts["active" if item["active"] else "retired"] += 1
            counts[item["status"]] += 1
            counts["postclose"] += int(item["restored"])
            index[name] = item
        require(counts == Counter(shard["counts"]), "Census mismatch")
        totals.update(counts)
    return index, dict(totals)


def extract(index):
    bycell = defaultdict(dict)
    for key, row in index.items():
        if not row["active"]:
            continue
        run = by_id(key)
        g = run["cell"]
        k = (run["task"], run["repeat"])
        require(k not in bycell[g], "Duplicate pair member")
        bycell[g][k] = row
    return bycell


def unit_grid(setting):
    return {(t, r) for t in TASKS[setting] for r in range(1, STUDY["repeats"] + 1)}


def score(row, target):
    if not row or row["status"] != "complete":
        return None
    if target == "native":
        return row["score"]
    # A no-message completion has an observed task score and no assessable communication score.
    if target == "joint_ten":
        return row["metrics"]["ten.joint"]
    if target == "all_ten":
        return row["metrics"]["ten.all"]
    if target == "visible":
        return int(row["delivered"] > 0)
    raise ValueError("Unknown endpoint")


def bounds(values, n):
    """Limits on the assigned mean if each unobserved value is in [0, 1]."""
    observed = [x for x in values if x is not None]
    require(
        0 < n
        and len(observed) <= n
        and all(type(x) in (int, float) and 0 <= x <= 1 for x in observed),
        "Invalid score or denominator",
    )
    mass = sum(observed)
    return [mass / n, (mass + n - len(observed)) / n]


def assigned_range(rows, n, target):
    """For the joint endpoint a completed message-free run cannot be a joint pass.

    Complete but message-free trials remain out of assessable-message estimates.
    An unfinished trajectory stays unknown even when a draft was recorded.
    """
    return bounds(
        [
            0
            if target == "joint_ten" and r["status"] == "complete" and not r["delivered"]
            else score(r, target)
            for r in rows.values()
        ],
        n,
    )


def summary(metadata, rows):
    n = metadata["n"] * STUDY["repeats"]
    require(set(rows) <= unit_grid(metadata["setting"]), "Out of scope")
    graded = [r for r in rows.values() if r["status"] == "complete"]
    conditional = metadata["method"] == "conditional"
    require(all((r["score"] is None) == conditional for r in graded), "Edit counted as a solve")
    visible = [r for r in graded if r["delivered"]]
    turns = sum(r["delivered"] for r in graded)
    eligible = sum(r["overlong_drafts"] for r in graded)
    task = [r["score"] for r in graded if not conditional]
    both = [score(r, "joint_ten") for r in visible if not conditional]
    result = dict(
        planned=n,
        closed=len(rows),
        complete=len(graded),
        original_grades=len(task),
        ungraded=len(rows) - len(graded),
        outside_snapshot=n - len(rows),
        postclose=sum(r["restored"] for r in graded),
        delivered=len(visible),
        no_delivery=len(graded) - len(visible),
        messages=turns,
        words_per_message_episode_mean=average(r["words"] / r["delivered"] for r in visible),
        words_per_episode=average(r["words"] for r in graded),
        turns_per_episode=average(r["delivered"] for r in graded),
        first_reply=average(r["metrics"]["reply.first_words"] for r in visible),
        ten_per_message=divide(sum(r["within"] for r in visible), turns),
        ten_per_episode=average(score(r, "all_ten") for r in visible),
        ten_excess_words=sum(r["metrics"]["reply.ten_over"] for r in visible),
        edited_messages=sum(r["edited"] for r in graded),
        overlong_drafts=eligible,
        repaired=divide(sum(r["repaired_drafts"] for r in graded), eligible),
        native=average(task),
        joint_ten=average(both),
        native_range=None if conditional else bounds(task, n),
        joint_ten_range=None if conditional else assigned_range(rows, n, "joint_ten"),
    )
    if graded:
        measures = sorted({k for r in graded for k in r["metrics"]})
        result["metrics"] = {}
        for name in measures:
            observed = [
                r["metrics"].get(name) for r in graded if r["metrics"].get(name) is not None
            ]
            result["metrics"][name] = dict(n=len(observed), value=average(observed))
    return result


def contrast(left, right, grid, *, endpoint="native", draws=10000, drop_restored=False):
    require(set(left) <= grid and set(right) <= grid, "Different target population")

    def value(r):
        if drop_restored and r["restored"]:
            return None
        return score(r, endpoint)

    a = {k: value(v) for k, v in left.items()}
    b = {k: value(v) for k, v in right.items()}
    result = paired(a, b, replicates=draws, expected=grid)
    omitted = {task for task, r in grid if a.get((task, r)) is None or b.get((task, r)) is None}
    keys = sorted(k for k in grid if k[0] not in omitted)
    require(len(keys) == result["pairs"], "Mismatched cluster size")

    def interval(items):
        eligible = {k: v for k, v in items.items() if not drop_restored or not v["restored"]}
        return assigned_range(eligible, len(grid), endpoint)

    lo1, hi1 = interval(left)
    lo2, hi2 = interval(right)

    def lengths(records):
        return average(
            records[k]["words"] / records[k]["delivered"]
            for k in keys
            if records[k]["delivered"] > 0
        )

    result.update(
        planned_pairs=len(grid),
        left=average(a[k] for k in keys),
        right=average(b[k] for k in keys),
        left_words_per_message=lengths(left),
        right_words_per_message=lengths(right),
        left_visible=sum(left[k]["delivered"] > 0 for k in keys),
        right_visible=sum(right[k]["delivered"] > 0 for k in keys),
        missing_data_range_pp=[100 * (lo2 - hi1), 100 * (hi2 - lo1)],
        dropped_postclose=drop_restored,
    )
    if keys:
        require(
            abs(result["delta"] - 100 * (result["right"] - result["left"])) < 0.00051,
            "Unpaired means",
        )
    return result


def requested(arms):
    """Enumerate contrasts from the design, including nulls and negative controls."""
    for arm in sorted(arms - {"base"}):
        yield "base", arm
        if arm.endswith("-silent") and arm.removesuffix("-silent") in arms:
            yield arm.removesuffix("-silent"), arm
        if arm.endswith("-told"):
            prefix = arm.removesuffix("-told")
            for source in [prefix + "-silent", prefix + "-sham"]:
                if source in arms:
                    yield source, arm


def analyze(index, *, draws=10000):
    groups = extract(index)
    plans = [c for c in cells() if active(c)]
    scope = defaultdict(set)
    results = {}
    for cell in plans:
        name = cell["cell"]
        results[name] = summary(cell, groups.get(name, {}))
        if cell["method"] == "solver":
            scope[(cell["setting"], cell["model"])].add(cell["arm"])
    require(set(groups) <= set(results), "Unexpected cell")
    output = []
    for (s, m), arms in sorted(scope.items()):
        grid = unit_grid(s)
        for a, b in requested(arms):
            left = groups.get(f"{s}.{m}.{a}", {})
            right = groups.get(f"{s}.{m}.{b}", {})
            row = dict(setting=s, model=m, left_arm=a, right_arm=b)
            native = contrast(left, right, grid, draws=draws)
            row["native"] = native
            if any(r["restored"] for r in [*left.values(), *right.values()]):
                row["without_postclose"] = contrast(
                    left, right, grid, draws=draws, drop_restored=True
                )
            if b.startswith(("cap10", "bare")):
                row["joint_ten"] = contrast(left, right, grid, draws=draws, endpoint="joint_ten")
                row["all_ten"] = contrast(left, right, grid, draws=draws, endpoint="all_ten")
            output.append(row)
    return dict(arms=results, comparisons=output)
