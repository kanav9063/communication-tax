"""Read-only census of assigned, attempted, closed and replicated study work.

A pending ID is never a dispatch decision. Never infer completion from process
exit or a numeric task grade. A second, independent score audit still applies.
"""

import argparse
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import file_digest
from pathlib import Path

from comtax.dispatch import validate_job
from comtax.ledger import digest
from comtax.placement import worker_for
from comtax.plan import read, require, schedule
from comtax.release import sha256
from comtax.routing import plan_hash
from comtax.site import private_write
from ops import postclose
from ops.intake import CHANGE, active
from ops.lineage import verified_measures
from ops.packets import check_job

CORE = ("published", "revised", "bank")
EVIDENCE = ("job.json", "receipt.json", "copy.sqlite", "worker.log")


def fingerprint(path):
    require(path.is_file() and not path.is_symlink(), "Missing or linked file")
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def archived(folder, replicas):
    """Check entire returned copies, including diagnostics, against the live source."""
    copies = [root / folder.name for root in replicas if (root / folder.name).exists()]
    if not copies:
        return False
    for name in EVIDENCE + postclose.evidence_names(folder):
        original = fingerprint(folder / name)
        for copy in copies:
            require(fingerprint(copy / name) == original, "Replica mismatch")
    return True


def closed(folder, row, worker, incidents):
    receipt = check_job(folder, "study")
    job = json.loads((folder / "job.json").read_bytes())
    require(validate_job(job) == row and job["metadata"]["worker"] == worker, "Wrong assignment")
    info = receipt["audit"]
    require(
        info["aid"] == f"study:{row['run']}:{job['attempt']}"
        and info["run"] == folder.name
        and info["lane"] == "study"
        and sha256(info["head"]),
        "Wrong audit",
    )
    for name in EVIDENCE + postclose.evidence_names(folder):
        path = folder / name
        require(path.is_file() and not path.is_symlink(), "Incomplete packet")
    require((folder / "copy.sqlite").stat().st_size > 0, "Empty backup")
    bill = receipt["cost"]["total"]
    duration, price = receipt["elapsed_s"], bill["usd_known"]
    require(all(math.isfinite(x) and x >= 0 for x in (duration, price)), "Invalid usage")
    require(not bill.get("unknown_cost") and not bill.get("missing_response"), "Partial usage")
    marker = incidents / (folder.name + ".json")
    if info["status"] == "complete":
        require(
            receipt["restored"]
            and not receipt.get("worker_error")
            and not receipt.get("grading_error")
            and not marker.exists()
            and verified_measures(folder, receipt, row["method"]),
            "Inconsistent closure",
        )
        state = "closed"
    elif info["status"] == "failure" and marker.is_file():
        from ops.incidents import EMPTY_CLAUDE, PARTIAL_OUTPUT, SIMULATOR_REFUSAL, incident

        frozen = json.loads(marker.read_bytes())
        proof = incident(
            folder,
            reviewed_simulator_refusal=frozen.get("classification") == SIMULATOR_REFUSAL,
            reviewed_partial=frozen.get("classification") == PARTIAL_OUTPUT,
            reviewed_empty=frozen.get("classification") == EMPTY_CLAUDE,
        )
        require(proof == frozen, "Changed incident")
        state = "incomplete"
    else:
        state = "hold"
    return state, dict(head=info["head"], usd=price, seconds=duration, calls=bill["requests"])


def inspect_folder(folder, row, worker, replicas):
    if not folder.exists() and not folder.is_symlink():
        return "unstarted", {}
    if not folder.is_dir() or folder.is_symlink():
        return "hold", {"error": "InvalidFolder"}
    if not (folder / "receipt.json").is_file():
        return "open", {}
    try:
        state, record = closed(folder, row, worker, folder.parent.parent / "incidents")
        if replicas:
            record["copied"] = archived(folder, replicas)
        return state, record
    except (KeyError, TypeError, OSError, RuntimeError, ValueError, IndexError) as exc:
        return "hold", {"error": type(exc).__name__}


def census(root, worker, replicas, rows):
    """Read missing arms separately from incomplete attempts and intact failed answers."""
    source = root / "runs"
    require(source.is_dir() and all(p.is_dir() for p in replicas), "Study or replica missing")
    found = {p.name for p in source.iterdir()}
    route = defaultdict(Counter)
    groups = defaultdict(Counter)
    records = {}
    costs = Counter()
    seen = set()
    total = Counter()
    retired = {}
    for row in rows:
        if worker_for(row) != worker:
            continue
        run = row["run"]
        require(run not in seen, "Duplicate assignment")
        seen.add(run)
        if not active(row) and run not in found:
            continue
        state, meta = inspect_folder(source / run, row, worker, replicas)
        found.discard(run)
        if not active(row):
            retired[run] = dict(status=state, **meta)
            continue
        arm = ".".join(str(row[k]) for k in ("wave", "setting", "model", "repeat", "method"))
        group = ".".join((arm, run.split(".")[3]))
        total[state] += 1
        route[arm][state] += 1
        groups[group][state] += 1
        if meta.get("copied"):
            costs["replicated"] += 1
        if "usd" in meta:
            costs["usd"] += meta["usd"]
            costs["calls"] += meta["calls"]
        records[run] = dict(status=state, **meta)
    require(not found, "Unassigned or foreign run directory")
    return dict(
        plan=plan_hash(),
        change=digest(CHANGE),
        worker=worker,
        utc=datetime.now(timezone.utc).isoformat(),
        counts=dict(total),
        complete_blocks=sum(set(g) == {"closed"} for g in groups.values()),
        blocks=len(groups),
        routes=dict(route),
        retired=retired,
        usage=dict(costs),
        records=records,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--worker", type=int, required=True, choices=(2, 3, 4, 5))
    parser.add_argument("--replica", type=Path, action="append", default=[])
    args = parser.parse_args()
    os.umask(0o077)
    report = census(args.root, args.worker, args.replica, schedule())
    target = read("checks/enrollment.json")["workers"][str(args.worker)]
    require(len(report["records"]) == target["solver"] + target["conditional"], "Assignment gap")
    private_write(args.output, report)
    print(
        json.dumps(
            {
                k: v
                for k, v in report.items()
                if k not in ("records", "retired", "routes", "plan", "change")
            }
        )
    )


if __name__ == "__main__":
    main()
