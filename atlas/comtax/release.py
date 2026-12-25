"""Locally verifiable trial metadata. This module never approves a release or starts a job."""

import hashlib
import re
from functools import lru_cache

from .identity import expected
from .ledger import digest
from .plan import ROOT, SETTINGS, read, require

RELEASE = "comtax.release/1"
REQUIRED = ("provider", "environment", "approval", "replica", "capacity", "scorer")
LIMITS = {
    "published": 100,
    "revised": 100,
    "bank": 100,
    "car": 40,
    "sql": 40,
    "hil": 40,
    "verified": 100,
    "opening": 100,
    "dialogue": 100,
    "pro": 100,
}


def adapter(s):
    if s in ("published", "revised", "bank"):
        return "tau/1"
    if s in ("sql", "hil"):
        return "sql/1"
    if s == "car":
        return "car/1"
    require(SETTINGS[s]["coding"], "Unknown environment family")
    return "repo/1"


@lru_cache(maxsize=1)
def code_receipt():
    # Relative paths are stable for a clean checkout and a read-only container mount.
    files = sorted(p for d in ("comtax", "behavior") for p in (ROOT / d).rglob("*.py"))
    sources = [
        ROOT / "catalog" / k
        for k in (
            "study.json",
            "matrix_tasks.csv",
            "prompts.json",
            "car-splits.json",
            "source-receipt.json",
            "transport.json",
            "bindings.json",
            "customers.json",
            "letters.json",
            "blocks.json",
            "coding_tasks.csv",
            "swe-lock.json",
            "pro-v2.sha256",
            "sql-lock.json",
            "style-lock.json",
            "checks/environment.json",
            "planning.json",
            "checks/placement.json",
            "checks/sql.json",
        )
    ]
    originals = [
        ROOT.parent / "experiments/telecom" / k for k in ("tasks.json", "manual_edits.json")
    ]
    return digest(
        {
            str(f.relative_to(ROOT.parent)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in files + sources + originals
        }
    )


def sha256(x):
    return type(x) is str and re.fullmatch("[0-9a-f]{64}", x) and x != "0" * 64


def validate(row, meta, *, setup=False):
    """Check the binding to a release decision. Evidence and approval must be reviewed separately."""
    from .routing import plan_hash

    receipt = meta.get("release_receipt")
    require(
        type(receipt) is dict and receipt.get("schema") == RELEASE, "A release record is required"
    )
    require(
        receipt.get("plan") == plan_hash() and receipt.get("runtime") == code_receipt(),
        "Release does not match code or plan",
    )
    require(
        receipt.get("setting") == row["setting"]
        and receipt.get("model") == row["model"]
        and receipt.get("wave") == row["wave"],
        "Batch was not cleared",
    )
    require(
        type(meta.get("worker")) is int
        and meta["worker"] in (2, 3, 4, 5)
        and receipt["worker"] == meta["worker"],
        "Unrecognized worker",
    )
    from .placement import worker_for

    require(worker_for(row) == meta["worker"], "Wrong worker for this task and repeat")
    require(
        receipt["placement"] == read("checks/placement.json")["map_hash"],
        "Worker assignment changed",
    )
    require(
        sha256(meta["task_hash"]) and meta["task_hash"] == expected(row),
        "Task fingerprint mismatch",
    )
    require(
        meta["approval_id"] and digest(meta["approval_id"]) == receipt["approval"],
        "No matching decision",
    )
    require(
        all(sha256(receipt.get(field)) for field in REQUIRED),
        "A required preflight receipt is missing",
    )
    require(
        type(meta.get("git_sha")) is str and re.fullmatch(r"[0-9a-f]{40}", meta["git_sha"]),
        "Source revision required",
    )
    require(
        meta["git_sha"] == receipt["git_sha"] and meta["benchmark_rev"] and meta["evaluator"],
        "Missing provenance",
    )
    require(sha256(meta["image_digest"].removeprefix("sha256:")), "Missing image digest")
    require(
        meta.get("run_config") == digest(read("transport.json")), "Provider configuration drift"
    )
    require(meta["limits"] == {"steps": LIMITS[row["setting"]]}, "Wrong step limit")
    require(
        receipt["environment_id"]
        == digest(
            {
                k: meta[k]
                for k in ("benchmark_rev", "image_digest", "run_config", "limits", "evaluator")
            }
        ),
        "Environment receipt changed",
    )
    if row["method"] == "solver" and not setup:
        require(
            meta.get("loaded") == expected(row) and meta.get("adapter") == adapter(row["setting"]),
            "Attempt did not load the registered task",
        )
        if row["setting"] in ("published", "revised", "bank"):
            from .customer import check

            check(row, meta)
        n = meta.get("step_limit") or meta.get("limits_effective", {}).get("steps")
        require(n == meta["limits"]["steps"], "Adapter step count differs from registered limit")
    return digest(receipt)
