"""Run a bounded set of complete matched interactive blocks on a single worker.

The default is a dry run. Never consume a failed job as a failed task, infer a
release from an old pilot, choose by outcome, or substitute an endpoint.
"""

import argparse
import json
import os
import time
from argparse import Namespace
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from comtax.dispatch import endpoints
from comtax.ledger import digest
from comtax.placement import worker_for
from comtax.plan import by_id, require, schedule
from comtax.release import LIMITS
from comtax.site import private_write
from ops.continuity import Continuity
from ops.intake import active, remaining
from ops.lineage import check_parent, copy_parent, verified_measures
from ops.qualification import capacity, order, qualify
from ops.worker import ENVIRONMENTS, run_worker, worker_command


def select(rows, *, setting, model, wave, worker, repeat, offset, blocks, method="solver"):
    """Retain the manifest order. An offset counts tasks, never prompt rows."""
    groups = {}
    for row in rows:
        if (row["setting"], row["model"], row["wave"], row["repeat"]) != (
            setting,
            model,
            wave,
            repeat,
        ):
            continue
        if worker_for(row) != worker:
            continue
        if row["method"] != method:
            continue
        groups.setdefault(row["task"], []).append(row)
    matched = [
        [v for v in group if active(v)] for group in list(groups.values())[offset : offset + blocks]
    ]
    require(
        offset >= 0 and len(matched) == blocks and blocks >= 1, "Insufficient registered blocks"
    )
    arms = {r["arm"] for r in matched[0]}
    require(
        len(arms) > 1
        and all(len(g) == len(arms) and {r["arm"] for r in g} == arms for g in matched),
        "Incomplete or duplicate arm",
    )
    return [r for g in matched for r in g]


def one(args, number, job):
    run = job["run"]
    output = args.root / "runs" / run
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    opt = Namespace(
        run=run,
        output=output,
        name=f"{args.prefix}-{number}",
        image=args.image,
        native=args.native,
        inputs=args.inputs,
        style=args.style,
        resource_profile=args.resource_profile,
    )
    cmd = worker_command(opt, ENVIRONMENTS[args.setting])
    return perform(args, job, opt, cmd)


def perform(args, job, opt, cmd):
    """Retain the same ledger and audit path for repository and dialogue jobs."""
    run, output = job["run"], opt.output
    limits = {k: 2 * LIMITS[args.setting] + 8 for k in endpoints(by_id(run))}
    private_write(output / "job.json", job)
    if job["parent"]:
        registered = copy_parent(
            args.root / "runs" / by_id(run)["parent"], output / "run.sqlite", job
        )
        require(registered == args.parent_digests[job["parent"]], "Parent changed after admission")
        limits = {k: 1 for k in limits}
    summary = run_worker(opt, cmd, job, limits)
    audit = summary.get("audit", {})
    total = summary.get("cost", {}).get("total", {})
    ok = (
        summary.get("restored")
        and audit.get("status") == "complete"
        and not total.get("unknown_cost")
        and not total.get("missing_response")
        and not summary.get("worker_error")
        and verified_measures(output, summary, by_id(run)["method"])
        and not summary.get("grading_error")
    )
    return {
        "run": run,
        "status": audit.get("status", "missing"),
        "ready": bool(ok),
        "calls": total.get("requests"),
        "duration": summary["elapsed_s"],
        "usd": total.get("usd_known"),
        "restored": summary.get("restored"),
    }


def bounded(args, jobs, folder, policy=None, *, executor=None, ram=None):
    """Stop on an integrity incident and drain calls already sent."""
    control = Continuity(args.root, policy)
    reports = []
    reason = None
    queue = iter(enumerate(jobs, args.first))
    active = {}
    accepting = True
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        while active or accepting:
            while accepting and len(active) < args.jobs:
                item = next(queue, None)
                if item is None or (args.root / "STOP").exists():
                    if item is not None:
                        reason = "operator-stop"
                    accepting = False
                    break
                number, job = item
                try:
                    capacity(args.root, args.jobs, ram or (10 if args.setting == "car" else 4))
                except Exception:
                    reason = "capacity-check"
                    accepting = False
                    break
                active[pool.submit(executor or one, args, number, job)] = job["run"]
            if not active:
                break
            completed, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in completed:
                run = active.pop(future)
                try:
                    report = future.result()
                except Exception as exc:
                    report = {"run": run, "ready": False, "error": type(exc).__name__}
                reports.append(report)
                accepting = control.record(report) and accepting
                private_write(folder / "status" / (run + ".json"), report)
                print(json.dumps(report), flush=True)
    done = len(reports) == len(jobs) and all(r["ready"] for r in reports)
    private_write(
        folder / "summary.json",
        dict(
            done=done,
            drained=len(reports) == len(jobs),
            stopped=control.stopped or reason,
            planned=len(jobs),
            records=reports,
        ),
    )
    return done


def main(args):
    require(
        args.setting in ("published", "revised", "bank", "car", "hil", "sql"),
        "Use a separate controller for repository tasks",
    )
    rows = select(
        schedule(),
        **{
            k: getattr(args, k)
            for k in ("setting", "model", "worker", "repeat", "wave", "offset", "blocks", "method")
        },
    )
    evidence = qualify(args, rows[0])
    decision = json.loads(args.review.read_bytes())
    args.resource_profile = evidence["capacity"]["resource_profile"]
    require(
        args.resource_profile == decision.get("resource_profile", "standard"), "Changed host budget"
    )
    require(
        args.repeat == decision["repeat"]
        and args.offset == decision["offset"]
        and args.method == decision.get("method", "solver"),
        "Unreviewed portion",
    )
    policy = decision.get("continuity")
    Continuity(args.root, policy)  # Reject a malformed policy during dry review.
    rows = remaining(args.root, rows, decision)
    jobs = [
        order(
            row,
            args.worker,
            args.revision,
            args.image,
            decision["evaluator"],
            evidence,
            digest(decision),
        )
        for row in rows
    ]
    return register(
        args, rows, jobs, decision, evidence, ram=evidence["capacity"]["max_worker_gib"]
    )


def register(args, rows, jobs, decision, evidence, *, executor=None, ram=None):
    """Bind the immutable order and optional final-only parents before admission."""
    require([j["run"] for j in jobs] == [r["run"] for r in rows] and jobs, "Changed order")
    policy = decision.get("continuity")
    Continuity(args.root, policy)
    require(
        not any((args.root / "runs" / r["run"]).exists() for r in rows),
        "Already attempted. Review before retry",
    )
    parents = {}
    for job in jobs:
        name = job["parent"]
        if name and name not in parents:
            source = args.root / "runs" / by_id(job["run"])["parent"]
            parents[name] = check_parent(source, job)
    if parents:
        require(parents == decision.get("parents"), "Unreviewed source for a final-only edit")
    args.parent_digests = parents
    folder = args.root / "batches" / args.batch
    folder.mkdir(exist_ok=False, parents=True, mode=0o700)
    private_write(folder / "evidence.json", evidence)
    private_write(folder / "decision.json", decision)
    private_write(folder / "order.json", jobs)
    if parents:
        private_write(folder / "parents.json", parents)
    print(
        json.dumps(
            dict(
                count=len(rows),
                first=rows[0]["run"],
                order=digest([r["run"] for r in rows]),
                parallel=args.jobs,
                live=args.authorized_study,
            )
        ),
        flush=True,
    )
    if not args.authorized_study:
        return True
    start = time.monotonic()
    completed = bounded(args, jobs, folder, policy, executor=executor, ram=ram)
    print(
        "Clean close" if completed else "Review required",
        round(time.monotonic() - start, 2),
        flush=True,
    )
    return completed


if __name__ == "__main__":
    import re

    p = argparse.ArgumentParser(description=__doc__)
    for arg in (
        "root",
        "environment",
        "native",
        "pilots",
        "replica",
        "review",
        "probes",
        "inputs",
        "style",
    ):
        p.add_argument("--" + arg, type=Path, required=arg not in ("inputs", "style"))
    for arg in ("worker", "jobs", "blocks", "offset", "first", "repeat"):
        p.add_argument("--" + arg, type=int, required=True)
    for arg in ("model", "wave", "setting", "image", "prefix", "revision", "approval", "batch"):
        p.add_argument("--" + arg, required=True)
    p.add_argument("--method", choices=("solver", "conditional"), default="solver")
    p.add_argument("--authorized-study", action="store_true")
    args = p.parse_args()
    require(re.fullmatch("[a-z0-9][a-z0-9-]{1,80}", args.batch), "Invalid batch name")
    os.umask(0o077)
    raise SystemExit(0 if main(args) else 2)
