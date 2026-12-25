"""Build a private decision record for one solver, setting and worker.

The operator reviews recorded pilot evidence before calling this module. No
pilot outcome selects a study task. The pilot and study never share a journal.
"""

import json
import shutil
from pathlib import Path
from statistics import median

from behavior import LABELS, describe
from comtax.audit import inspect
from comtax.custody import finance
from comtax.dispatch import job_for
from comtax.identity import expected
from comtax.ledger import Ledger, digest
from comtax.plan import by_id, read, require
from comtax.release import LIMITS, RELEASE, REQUIRED, code_receipt
from comtax.routing import plan_hash

from .worker import ENVIRONMENTS, verified_probes, worker_limits


def capacity(root, workers, ram):
    """Recheck live disk and MemAvailable at admission. Leave extra host headroom."""
    memory = Path("/proc/meminfo").read_text().splitlines()
    available = next(int(r.split()[1]) for r in memory if r.startswith("MemAvailable:")) / 1024**2
    disk = shutil.disk_usage(root).free / 1024**3
    require(available > 56 + workers * ram and disk > 515 + workers, "Worker reserve")
    return {
        "memory_gib": int(available),
        "disk_gib": int(disk),
        "parallel": workers,
        "max_worker_gib": ram,
    }


def pilot_record(folder, replica, run, image):
    path = folder / run
    receipt = json.loads((path / "receipt.json").read_bytes())
    require(
        receipt["restored"]
        and not receipt["worker_error"]
        and receipt["lane"] == "pilot"
        and receipt["run"] == run,
        "Pilot recovery missing",
    )
    work = json.loads((path / "job.json").read_bytes())
    require(
        work["metadata"]["image_digest"] == image and work["plan"] == plan_hash(),
        "Pilot context changed",
    )
    db = path / "copy.sqlite"
    backup = replica / run / "copy.sqlite"
    require(db.read_bytes() == backup.read_bytes(), "Replica differs from pilot")
    with Ledger(backup, read_only=True) as log:
        log.quick_check()
        [(aid, lane, identity, n)] = log.attempts()
        require((lane, identity, n) == ("pilot", run, 1), "Wrong pilot")
        audit = inspect(log, aid)
        require(audit == receipt["audit"] and audit["status"] == "complete", "Pilot audit mismatch")
        tx = log.trace(aid)
        costs = finance(log, "pilot")["total"]
        require(
            not costs.get("unknown_cost") and not costs.get("missing_response"), "Incomplete usage"
        )
        measured = describe(log, tx, strict=False)
        require(
            measured and sum(audit["calls"].values()) == costs["requests"],
            "Missing diagnostic evidence",
        )
        return dict(
            run=run,
            head=audit["head"],
            calls=costs["requests"],
            duration=receipt["elapsed_s"],
            input=costs["input"],
            output=costs["output"],
            cached=costs.get("cache_read", 0),
            usd=costs["usd_known"],
            size=db.stat().st_size,
            events=len(tx),
            measures=len(measured),
            flags=audit["flags"],
            observed=any(e["kind"] == "snapshot" for e in tx),
        )


def verify_style(row, style, pilots):
    """Do not start a full block with an unresolved private instruction."""
    if row["wave"] != "P2":
        return
    from comtax.optional_style import placeholder
    from comtax.plan import prompt

    for arm in ("simple-skill", "simple-skill-silent"):
        require(
            style and style.is_file() and not placeholder(prompt(arm, row["setting"])),
            "Load the registered private instruction before a style block",
        )
    if row["setting"] == "published":
        require(
            any(
                {"base", "simple-skill", "simple-skill-silent"}
                <= {r["arm"] for r in pilots if (r["task"], r["repeat"]) == pair}
                for pair in {(r["task"], r["repeat"]) for r in pilots}
            ),
            "Missing matched style pilot routes",
        )


def qualify(args, row):
    s, m = row["setting"], row["model"]
    group = ENVIRONMENTS[s]
    evidence = json.loads(args.review.read_bytes())
    require(
        evidence["model"] == m
        and evidence["setting"] == s
        and evidence["worker"] == args.worker
        and evidence["wave"] == row["wave"]
        and evidence["authorized"] == args.approval
        and evidence["decision"] == "release"
        and evidence["reviewed"]
        and evidence["limits"],
        "Need a specific, reviewed decision",
    )
    require(
        evidence["runtime"] == code_receipt() and evidence["plan"] == plan_hash(), "Review is stale"
    )
    probes = verified_probes(row, args.probes)
    records = [
        pilot_record(args.pilots, args.replica, run, args.image) for run in evidence["pilots"]
    ]
    rows = [by_id(x["run"]) for x in records]
    require(
        len(rows) >= 2
        and all(r["setting"] == s and r["model"] == m for r in rows)
        and len({r["run"] for r in rows}) == len(rows),
        "Pilot cohort",
    )
    verify_style(row, getattr(args, "style", None), rows)
    pair = {(r["task"], r["repeat"]) for r in rows if r["arm"] == "base"}
    require(
        any((r["task"], r["repeat"]) in pair and r["arm"] != "base" for r in rows),
        "No matched pilot",
    )
    if s == "published":
        # The two announcement controls are assigned only to P0 solvers.
        from comtax.plan import wave

        required = {"base", "cap10", "cap10-silent"}
        if wave(s, m, "cap10-told"):
            required.update(("cap10-told", "cap10-sham"))
        require(
            any(
                required <= {r["arm"] for r in rows if (r["task"], r["repeat"]) == key}
                for key in pair
            )
            and any(rec["observed"] for rec in records),
            "Need all applicable pilot routes and a recorded state test",
        )
    environment = read("checks/environment.json")["workers"][group]
    require(json.loads(args.environment.read_bytes()) == environment, "Environment recheck failed")
    profile = evidence.get("resource_profile", "standard")
    cores, ram = worker_limits(group, profile)
    admission = capacity(args.root, args.jobs, ram)
    limits = evidence["limits"]
    require(
        1 <= args.jobs <= limits["jobs"] <= 16 and 1 <= args.blocks <= limits["blocks"],
        "Outside reviewed scope",
    )
    admission.update(
        max_worker_cpus=cores,
        resource_profile=profile,
        median_seconds=median(v["duration"] for v in records),
        measured_calls=sum(v["calls"] for v in records),
        measured_usd=sum(v["usd"] for v in records),
        limits=limits,
    )
    bundle = {
        "approval": args.approval,
        "provider": probes,
        "environment": environment,
        "replica": records,
        "capacity": admission,
        "scorer": {
            "behavior": digest(LABELS),
            "verification": read("checks/behavior.json"),
            "grades": read("checks/grades.json"),
            "native": read("checks/" + group + "-flow.json"),
        },
    }
    require(set(bundle) == set(REQUIRED), "Wrong qualification fields")
    return bundle


def order(row, worker, revision, image, evaluator, evidence, review_hash):
    """Bind the receipt to the environment actually used in the immutable assignment."""
    s = row["setting"]
    env = {
        "benchmark_rev": digest(evidence["environment"]),
        "image_digest": image,
        "run_config": digest(read("transport.json")),
        "limits": {"steps": LIMITS[s]},
        "evaluator": evaluator,
    }
    receipt = {name: digest(evidence[name]) for name in REQUIRED}
    receipt.update(
        schema=RELEASE,
        plan=plan_hash(),
        runtime=code_receipt(),
        setting=s,
        model=row["model"],
        wave=row["wave"],
        worker=worker,
        git_sha=revision,
        placement=read("checks/placement.json")["map_hash"],
        environment_id=digest(env),
        review=review_hash,
    )
    metadata = dict(
        **env,
        git_sha=revision,
        worker=worker,
        task_hash=expected(row),
        approval_id=evidence["approval"],
        release_receipt=receipt,
    )
    parent = "study:" + row["parent"] + ":1" if row["method"] == "conditional" else None
    return job_for(row["run"], "study", metadata, parent=parent)
