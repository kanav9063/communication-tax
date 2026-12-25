"""Separate the cost and status of a final-only edit from its sealed input."""

import json

from comtax.audit import inspect
from comtax.custody import finance, inventory
from comtax.dispatch import validate_job
from comtax.ledger import Ledger, digest
from comtax.plan import by_id, require
from ops import postclose

BASE_METRICS = frozenset(
    (
        "ten.message",
        "ten.all",
        "ten.joint",
        "script.devanagari",
        "script.latin",
        "guideline.message",
        "guideline.episode",
        "style.list_marker",
        "work.solver_tools",
        "work.user_questions",
    )
)


def sufficient_count(receipt, method):
    """An edit never repeats or claims its parent's behavioral measurements."""
    n = receipt.get("score_count")
    if type(n) is not int:
        return False
    if method == "solver":
        return n > len(BASE_METRICS)
    if method == "conditional":
        return n == len(BASE_METRICS)
    return False


def verified_measures(folder, receipt, method):
    """Require the complete original grade set for a final-only edit."""
    if not sufficient_count(receipt, method):
        return False
    if method == "solver":
        return True
    with Ledger(postclose.database(folder), read_only=True) as log:
        [(aid, lane, run, _)] = targets(log, folder.name)
        scores = log.scores(aid)
        return (
            lane == receipt["lane"]
            and run == receipt["run"]
            and len(scores) == len(BASE_METRICS)
            and {v["metric"] for v in scores} == BASE_METRICS
            and inspect(log, aid) == receipt["audit"]
        )


def targets(log, run):
    """Return only attempts owned by this assignment. Validate any other contents."""
    row = by_id(run)
    rows = log.attempts()
    if row["method"] == "solver":
        require(all(r[2] == run for r in rows), "Unexpected solver in journal")
        return rows
    require(len(rows) >= 1, "Missing baseline")
    (aid, lane, original, number), *edits = rows
    require(
        original == row["parent"] and number == 1 and aid == f"{lane}:{original}:1",
        "Wrong baseline",
    )
    parent = inspect(log, aid)
    require(parent["status"] == "complete", "Baseline did not finish")
    for item, kind, identity, _ in edits:
        require(kind == lane and identity == run, "Unexpected child assignment")
        meta = log.trace(item)[0]["payload"]["meta"]
        require(
            meta["parent_aid"] == aid and meta["parent_head"] == parent["head"],
            "Edited a different final answer",
        )
    return edits


def check_parent(folder, job, *, target=None):
    """Validate a source for a dry plan or make an independent copy for one edit."""
    row = validate_job(job)
    require(row["method"] == "conditional", "Unexpected parent")
    require(folder.name == row["parent"], "Source folder mismatch")
    source = json.loads((folder / "job.json").read_bytes())
    require(
        validate_job(source) == by_id(row["parent"])
        and source["lane"] == job["lane"]
        and source["attempt"] == 1,
        "Unverified parent order",
    )
    receipt = postclose.read_receipt(folder)
    require(
        receipt["run"] == row["parent"]
        and receipt["lane"] == job["lane"]
        and receipt["restored"]
        and not receipt.get("grading_error")
        and not receipt.get("worker_error"),
        "Parent receipt unavailable",
    )
    with Ledger(postclose.database(folder), read_only=True) as log:
        log.db.execute("BEGIN")
        [(aid, lane, run, number)] = log.attempts()
        require(
            aid == job["parent"] and lane == job["lane"] and run == row["parent"] and number == 1,
            "Parent identity mismatch",
        )
        audit = inspect(log, aid)
        require(
            receipt["audit"] == audit
            and audit["status"] == "complete"
            and len(log.scores(aid)) == receipt["score_count"],
            "Parent record changed",
        )
        original = inventory(log)
        if target is not None:
            log.backup(target)
    if target is not None:
        with Ledger(target, read_only=True) as log:
            require(inventory(log) == original, "Copied parent changed")
    return digest(original)


def copy_parent(folder, target, job):
    """Never append to the actual baseline."""
    return check_parent(folder, job, target=target)


class _Owned:
    """Narrow finance to the new attempt. Physical inventory still sees both."""

    def __init__(self, log, run):
        self.log, self.run = log, run

    def attempts(self):
        return targets(self.log, self.run)

    def trace(self, aid):
        return self.log.trace(aid)


def expense(log, lane, run):
    owned = _Owned(log, run)
    total = finance(owned, lane)
    if not total["total"] and by_id(run)["method"] == "conditional":
        attempts = owned.attempts()
        if len(attempts) == 1 and attempts[0][1] == lane:
            result = inspect(log, attempts[0][0])
            if result["status"] == "complete" and not result["calls"]:
                total["total"].update(requests=0, usd_known=0)
    return total
