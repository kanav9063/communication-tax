"""Explicit, bounded release of offline repository tasks.

A dry run writes its order and evidence without any model call. A live run also
requires the exact reviewed issue list and the order hash from a separate dry
run. A working checkout and its evaluator never share a container number.
"""

import argparse
import os
import re
from pathlib import Path

from behavior import LABELS
from comtax.ledger import digest
from comtax.plan import TASKS, by_id, read, require, schedule
from comtax.release import code_receipt
from comtax.routing import plan_hash
from ops.continuity import Continuity
from ops.intake import remaining
from ops.qualification import capacity, order
from ops.repo_admission import load_checkout, private_json, validate_pilots
from ops.repo_pilot import command
from ops.worker import verified_probes
from study import perform, register, select


def planned(rows, args, decision):
    """Select entire issue blocks in manifest order. No selection by task score."""
    selections = decision["issues"]
    require(
        type(selections) is dict
        and len(selections) == args.blocks >= 1
        and set(selections) <= set(TASKS[args.setting]),
        "Expected a fixed registered issue list",
    )
    subset = (r for r in rows if r["task"] in selections)
    out = select(
        subset,
        setting=args.setting,
        model=args.model,
        wave=args.wave,
        worker=args.worker,
        repeat=args.repeat,
        method=args.method,
        offset=0,
        blocks=args.blocks,
    )
    require({r["task"] for r in out} == set(selections), "Incorrect worker or missing task")
    return out


def authorization(args):
    decision = private_json(args.review)
    require(
        all(
            decision[k] == getattr(args, k)
            for k in ("worker", "model", "setting", "method", "wave", "repeat")
        )
        and decision["authorized"] == args.approval
        and args.approval
        and decision["decision"] == "release"
        and decision["reviewed"]
        and decision["limits"]["blocks"] == args.blocks
        and 1 <= args.jobs <= decision["limits"]["jobs"] <= 16
        and decision["runtime"] == code_receipt()
        and decision["plan"] == plan_hash()
        and decision["evaluator"]
        == ("swe-pro-native" if args.setting == "pro" else "swe-verified-native"),
        "Missing or stale coding authorization",
    )
    Continuity(args.root, decision.get("continuity"))
    return decision


def evidence(args, row, decision, checkouts):
    records = validate_pilots(args, decision, row)
    memory = max(c.memory for c in checkouts.values())
    budget = capacity(args.root, args.jobs, memory)
    budget["max_worker_cpus"] = max(c.cpus for c in checkouts.values())
    budget["limits"] = decision["limits"]
    receipt = dict(
        approval=args.approval,
        provider=verified_probes(row, args.probes),
        replica=records,
        capacity=budget,
        scorer=dict(
            behavior=digest(LABELS),
            verification=read("checks/behavior.json"),
            grades=read("checks/grades.json"),
            native=read("checks/repo-flow.json"),
        ),
    )
    return receipt


def names(first, index):
    require(
        type(first) is int and type(index) is int and first >= 1 and index >= 0, "Invalid Box slot"
    )
    n = first + index * 2
    require(n + 1 <= 10**9, "Box numbers out of range")
    return n, n + 1


def one(args, number, job):
    row = by_id(job["run"])
    n, _ = names(args.first, number - args.first)
    frozen = args.checkouts[row["task"]]
    current = load_checkout(args, row["task"], frozen.path.name, installed=not job["parent"])
    require(current == frozen, "Checkout changed after review")
    require(
        job["metadata"]["image_digest"] == frozen.image
        and job["metadata"]["benchmark_rev"] == digest(frozen.environment),
        "Job uses different controls",
    )
    output = args.root / "runs" / job["run"]
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    opts = argparse.Namespace(run=job["run"], output=output)
    cmd = command(
        args.inputs, frozen.config, frozen.tests, output, n, args.library, style=args.style
    )
    return perform(args, job, opts, cmd)


def assert_order(args, jobs):
    """Runtime capacity measurements vary. Compare the fixed experiment fields."""
    if not args.authorized_study:
        return
    require(
        re.fullmatch(r"[a-z0-9][a-z0-9-]{1,80}", args.dry_batch or "")
        and args.dry_batch != args.batch,
        "Supply the reviewed dry batch",
    )
    folder = args.root / "batches" / args.dry_batch
    require(private_json(folder / "decision.json") == private_json(args.review), "Review changed")
    prior = private_json(folder / "order.json")
    require(len(jobs) == len(prior) > 0, "Changed order length")

    def stable(job):
        keys = ("run", "task", "runtime", "parent", "lane", "attempt", "plan")
        meta = job["metadata"]
        release = meta["release_receipt"]
        return (
            [job[k] for k in keys],
            {k: v for k, v in meta.items() if k != "release_receipt"},
            {k: v for k, v in release.items() if k != "capacity"},
        )

    require(
        all(stable(a) == stable(b) for a, b in zip(jobs, prior)), "Order or environment changed"
    )


def run(args):
    decision = authorization(args)
    rows = planned(schedule(), args, decision)
    checkouts = {}
    for task, config in decision["issues"].items():
        checkout = load_checkout(args, task, config["label"], installed=args.method == "solver")
        require(digest(checkout.environment) == config["proof"], "Reviewed checkout proof changed")
        checkouts[task] = checkout
    common = evidence(args, rows[0], decision, checkouts)
    rows = remaining(args.root, rows, decision)
    names(args.first, len(rows) - 1)
    jobs = []
    for row in rows:
        box = checkouts[row["task"]]
        bundle = dict(common, environment=box.environment)
        jobs.append(
            order(
                row,
                args.worker,
                args.revision,
                box.image,
                decision["evaluator"],
                bundle,
                digest(decision),
            )
        )
    assert_order(args, jobs)
    args.checkouts = checkouts
    packet = dict(common, environment={k: v.environment for k, v in checkouts.items()})
    return register(
        args, rows, jobs, decision, packet, executor=one, ram=common["capacity"]["max_worker_gib"]
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "inputs", "images", "pilots", "replica", "review", "probes", "style"):
        p.add_argument("--" + key, type=Path, required=key != "style")
    p.add_argument("--library", action="append", type=Path, default=[])
    for key in ("first", "repeat", "jobs", "blocks", "worker"):
        p.add_argument("--" + key, type=int, required=True)
    for key in ("model", "wave", "prefix", "revision", "approval", "batch"):
        p.add_argument("--" + key, required=True)
    p.add_argument("--setting", choices=("verified", "opening", "dialogue", "pro"), required=True)
    p.add_argument("--method", choices=("solver", "conditional"), required=True)
    p.add_argument("--dry-batch")
    p.add_argument("--authorized-study", action="store_true")
    args = p.parse_args()
    require(re.fullmatch(r"[a-z0-9][a-z0-9-]{1,80}", args.batch), "Invalid batch name")
    os.umask(0o077)
    return 0 if run(args) else 2


if __name__ == "__main__":
    raise SystemExit(main())
