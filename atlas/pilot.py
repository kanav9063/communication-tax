"""Run exactly one registered pilot with the same offline adapter and Vertex relay as a study.

This entry point cannot create study evidence. The authorized operator supplies
the private result directory and image plus a separately validated benchmark
installation. The worker has no cloud credentials or network. No implicit retries.
"""

import argparse
import json
import os
import re
import shutil
from pathlib import Path

from comtax.dispatch import job_for
from comtax.ledger import digest
from comtax.plan import by_id, read, require
from comtax.release import LIMITS, code_receipt
from comtax.site import private_write
from ops.intake import active
from ops.worker import ENVIRONMENTS, run_worker, verified_probes, worker_command


def execute(args):
    row = by_id(args.run)
    require(active(row), "Retired prompt")
    group = ENVIRONMENTS[row["setting"]]
    require(row["method"] == "solver", "Supply one independent noncoding solve")
    probes = verified_probes(row, args.probes)
    require(
        shutil.disk_usage(args.output.parent).free > 505 * 1024**3, "Insufficient scratch storage"
    )
    require(2 <= args.worker <= 5, "Unexpected worker")
    require(re.fullmatch("[a-f0-9]{40}", args.revision), "Supply checkout revision")
    args.output.mkdir(mode=0o700, exist_ok=False)
    cmd = worker_command(args, group)
    limit = LIMITS[row["setting"]]
    limits = {m: 2 * limit + 8 for m in probes}
    meta = dict(
        approval_id=args.approval,
        git_sha=args.revision,
        worker=args.worker,
        probes=probes,
        benchmark_rev=digest(read("checks/environment.json")["workers"][group]),
        image_digest=args.image,
        run_config=digest(read("transport.json")),
        operator_runtime=code_receipt(),
        purpose="Pilot only. Exclude from study outcomes.",
    )
    job = job_for(args.run, "pilot", meta)
    private_write(args.output / "job.json", job)
    return run_worker(args, cmd, job, limits)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run")
    p.add_argument("output", type=Path)
    p.add_argument("--worker", type=int, required=True)
    for flag in ("name", "image", "revision", "approval"):
        p.add_argument("--" + flag, required=True)
    for flag in ("native", "inputs", "probes", "style"):
        p.add_argument("--" + flag, type=Path, required=flag in ("native", "probes"))
    p.add_argument("--authorized-live-pilot", action="store_true", required=True)
    a = p.parse_args()
    os.umask(0o077)
    result = execute(a)
    audit = result.get("audit", {})
    print(
        json.dumps(
            dict(
                run=a.run,
                status=audit.get("status"),
                restored=result.get("restored"),
                elapsed=result["elapsed_s"],
            )
        )
    )
    if not result.get("restored") or audit.get("status") != "complete":
        raise SystemExit(2)
