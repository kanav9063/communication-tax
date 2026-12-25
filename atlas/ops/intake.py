"""Dated enrollment changes. Never renumber tasks or recompute a worker assignment.

Original runs stay addressable through the immutable public registry. This module
defines the active subset independently of any grade, outcome or transcript.
"""

import json
from collections import Counter
from datetime import datetime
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


def paused(root, worker):
    """Only named, unstarted assignments can be paused. Preserve the roster."""
    ids = set()
    directory = Path(root) / "pauses"
    require(not directory.is_symlink(), "Invalid pause location")
    for file in sorted(directory.glob("*.json")):
        require(file.is_file() and not file.is_symlink(), "Invalid pause record")
        d = json.loads(file.read_bytes())
        require(
            d.keys() == {"plan", "worker", "schema", "reason", "runs", "since"}
            and d["schema"] == "comtax.pause/1"
            and d["plan"] == plan_hash()
            and type(worker) is int
            and worker in (2, 3, 4, 5)
            and d["worker"] == worker
            and d["reason"] == "simulator-refusal"
            and datetime.fromisoformat(d["since"]).tzinfo is not None,
            "Review a pause before continuing",
        )
        names = d["runs"]
        require(
            isinstance(names, list)
            and names
            and all(isinstance(v, str) for v in names)
            and names == sorted(set(names))
            and ids.isdisjoint(names),
            "Invalid or repeated pause",
        )
        ids.update(names)
    return ids


def remaining(root, rows, decision):
    """Only accept the exact prior set enumerated by a reviewed continuation."""
    require(decision.get("change") == digest(CHANGE), "Missing or stale enrollment change")
    require(all(active(r) for r in rows), "Retired prompt")
    reserved = paused(root, decision.get("worker"))
    require(reserved.isdisjoint(r["run"] for r in rows), "Paused task needs separate review")
    exceptions = decision.get("incomplete", {})
    require(
        isinstance(exceptions, dict) and set(exceptions) <= {r["run"] for r in rows},
        "Unregistered incident",
    )
    for run, expected in exceptions.items():
        from ops.incidents import (
            COMMUNICATOR_FRAGMENT,
            EARLY_DISPATCH_END,
            EMPTY_CLAUDE,
            EMPTY_GEMMA,
            EMPTY_SIMULATOR_MARKER,
            MISSING_ACTION,
            PARTIAL_OUTPUT,
            RATE_LIMIT,
            READ_TIMEOUT,
            RELAY_STOP,
            SEAL_FAILED,
            SEAL_INTERRUPTED,
            SEAL_LIMIT,
            SEAL_QUARANTINE,
            SERVICE_UNAVAILABLE,
            SIMULATOR_FRAGMENT,
            SIMULATOR_REFUSAL,
            UNFINISHED_COMMAND,
            UNKNOWN_BLOCKER,
            reviewed,
        )

        frozen = json.loads((Path(root) / "incidents" / (run + ".json")).read_bytes())
        refusal = frozen.get("classification") in (SIMULATOR_REFUSAL, SIMULATOR_FRAGMENT)
        partial = frozen.get("classification") == PARTIAL_OUTPUT
        empty = frozen.get("classification") in (EMPTY_CLAUDE, EMPTY_GEMMA, EMPTY_SIMULATOR_MARKER)
        if (
            refusal
            or partial
            or empty
            or frozen.get("classification")
            in (
                MISSING_ACTION,
                SERVICE_UNAVAILABLE,
                RATE_LIMIT,
                READ_TIMEOUT,
                RELAY_STOP,
                UNFINISHED_COMMAND,
                SEAL_INTERRUPTED,
                SEAL_LIMIT,
                SEAL_FAILED,
                SEAL_QUARANTINE,
                UNKNOWN_BLOCKER,
                COMMUNICATOR_FRAGMENT,
                EARLY_DISPATCH_END,
            )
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
