"""Dated enrollment changes. Never renumber tasks or recompute a worker assignment.

Original runs stay addressable through the immutable public registry. This module
defines the active subset independently of any grade, outcome or transcript.
"""

import json
from collections import Counter
from pathlib import Path

from comtax.audit import inspect
from comtax.ledger import Ledger, digest
from comtax.placement import worker_for
from comtax.plan import require, schedule
from comtax.routing import plan_hash
from ops import postclose
from ops.lineage import targets, verified_measures

RETIRED = frozenset(("literal", "literal-silent"))
CHANGE = {
    "id": "2026-12-25-01",
    "requested_utc": "2026-12-25T08:13:12Z",
    "retired": sorted(RETIRED),
    "basis": "After study start, remove the short unquantified prompt and its paired editor. Retain minimize words and the original assignments.",
}


def active(row):
    return row["arm"] not in RETIRED


def inventory():
    totals = Counter()
    retired = Counter()
    groups = set()
    owners = {}
    for row in schedule():
        key = row["wave"] + "_" + row["method"]
        if not active(row):
            retired[key] += 1
            continue
        totals[key] += 1
        groups.add(row["cell"])
        slot = owners.setdefault(worker_for(row), Counter())
        slot[row["wave"]] += 1
        slot[row["method"]] += 1
        slot["repeat" + str(row["repeat"])] += 1
    return {
        "change": CHANGE,
        "change_hash": digest(CHANGE),
        "plan": plan_hash(),
        "active": dict(totals),
        "retired": dict(retired),
        "cells": len(groups),
        "records": sum(totals.values()),
        "workers": {str(k): dict(v) for k, v in owners.items()},
    }


def prior_heads(root, rows):
    """Return exact heads for closed, successful *executions*, including incorrect answers.

    Refuse unexpected, incomplete or failed worker records. These require separate
    incident review. A recovery decision cannot silently drop a problematic task.
    """
    seen = {}
    for row in rows:
        run = row["run"]
        folder = Path(root) / "runs" / run
        if not folder.exists():
            continue
        receipt = postclose.read_receipt(folder)
        require(
            receipt.get("restored")
            and not receipt.get("worker_error")
            and not receipt.get("grading_error"),
            "Open incident. Review before continuing",
        )
        require(verified_measures(folder, receipt, row["method"]), "Missing scores")
        with Ledger(postclose.database(folder), read_only=True) as log:
            [(aid, mode, identity, _)] = targets(log, run)
            require(mode == "study" and identity == run, "Unexpected prior record")
            info = inspect(log, aid)
            require(
                info == receipt["audit"] and info["status"] == "complete", "Unverified prior record"
            )
            scores = sorted(v["id"] for v in log.scores(aid))
            require(len(scores) == receipt["score_count"], "Changed grade inventory")
            seen[run] = digest([aid, info["head"], scores])
    return seen


def remaining(root, rows, decision):
    """Only accept the exact prior set enumerated by a reviewed continuation."""
    require(decision.get("change") == digest(CHANGE), "Missing or stale enrollment change")
    require(all(active(r) for r in rows), "Retired prompt")
    exceptions = decision.get("incomplete", {})
    require(
        isinstance(exceptions, dict) and set(exceptions) <= {r["run"] for r in rows},
        "Unregistered incident",
    )
    for run, expected in exceptions.items():
        from ops.incidents import (
            EMPTY_CLAUDE,
            PARTIAL_OUTPUT,
            READ_TIMEOUT,
            SIMULATOR_FRAGMENT,
            SIMULATOR_REFUSAL,
            UNFINISHED_COMMAND,
            reviewed,
        )

        frozen = json.loads((Path(root) / "incidents" / (run + ".json")).read_bytes())
        refusal = frozen.get("classification") in (SIMULATOR_REFUSAL, SIMULATOR_FRAGMENT)
        partial = frozen.get("classification") == PARTIAL_OUTPUT
        empty = frozen.get("classification") == EMPTY_CLAUDE
        if (
            refusal
            or partial
            or empty
            or frozen.get("classification") in (READ_TIMEOUT, UNFINISHED_COMMAND)
        ):
            require(
                decision.get("operator_holds", {}).get(run) == expected, "Operator review required"
            )
        proof = reviewed(Path(root) / "runs" / run, frozen)
        require(proof == frozen and digest(proof) == expected, "Unverified incomplete result")
    prior = prior_heads(root, [r for r in rows if r["run"] not in exceptions])
    require(prior == decision.get("completed", {}), "Different prior executions")
    pending = [r for r in rows if r["run"] not in prior and r["run"] not in exceptions]
    require(pending, "This portion is already complete")
    return pending


if __name__ == "__main__":
    print(json.dumps(inventory(), sort_keys=True, indent=2))
