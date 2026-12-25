"""Independently replay a sealed result after a missing worker confirmation.

Never edit the received ledger or its receipt. A failure before the native
finish, any missing call, or a mismatched grade stays on hold. Only the local
diagnostic attachments missed on exit can be added, in a separate database.
"""

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.analysis import attach_metrics
from comtax.audit import inspect
from comtax.dispatch import validate_job
from comtax.ledger import Ledger, digest
from comtax.plan import require
from comtax.site import private_write

EXTRA = ("replayed.sqlite", "postclose.json")
NAME = "sealed-exit-verification/1"


def file_hash(path):
    require(path.is_file() and not path.is_symlink(), "Missing source")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def evidence_names(folder):
    present = [(folder / name).is_file() for name in EXTRA]
    require(all(present) or not any(present), "Partial verification")
    return EXTRA if all(present) else ()


def database(folder):
    return folder / ("replayed.sqlite" if evidence_names(folder) else "copy.sqlite")


def deadline_candidate(raw):
    """Scope for manual replay, never proof of a timeout or a complete result.

    A container wall limit can close the protocol pipe during finalization.
    The relay then reports ValueError, which also has other causes. Restrict
    review to the outer command's deadline plus kill grace, with provider
    timings consistent with that deadline. Keep the error in the raw receipt.
    """
    duration = raw.get("elapsed_s", 0)
    seconds = raw.get("cost", {}).get("total", {}).get("ms", 0) / 1000
    return (
        raw.get("worker_error") == "ValueError"
        and raw.get("run", "").split(".")[0] in {"bank", "published", "revised"}
        and 2400 <= duration <= 2408
        and 2340 <= seconds <= duration
    )


def eligible(raw, run):
    require(
        raw["run"] == run
        and raw["lane"] == "study"
        and (raw["worker_error"] == "TimeoutExpired" or deadline_candidate(raw))
        and raw.get("restored") is False
        and not raw.get("grading_error")
        and raw["audit"]["status"] == "complete"
        and raw["audit"]["aid"] == "study:" + run + ":1"
        and raw["score_count"] == 10,
        "Require a sealed, billed original at a worker timeout or wall limit",
    )
    cost = raw["cost"]["total"]
    require(
        not cost.get("unknown_cost")
        and not cost.get("missing_response")
        and cost["requests"] > 0
        and cost["usd_known"] >= 0,
        "Missing service accounting",
    )


def read_receipt(folder, *, full=True):
    """Project a verified result and retain the original failure in its own report."""
    raw = json.loads((folder / "receipt.json").read_bytes())
    if not evidence_names(folder):
        return raw
    eligible(raw, folder.name)
    proof = json.loads((folder / "postclose.json").read_bytes())
    require(
        proof["schema"] == NAME
        and proof["receipt"] == digest(raw)
        and proof["run"] == folder.name
        and proof["head"] == raw["audit"]["head"]
        and proof["new_count"] > raw["score_count"]
        and proof["job"] == digest(json.loads((folder / "job.json").read_bytes())),
        "Receipt does not match post-exit evidence",
    )
    if deadline_candidate(raw):
        require(proof.get("confirmation") == "offline-replay-only", "Missing confirmation status")
    if full:
        require(
            proof["input"] == file_hash(folder / "copy.sqlite")
            and proof["output"] == file_hash(database(folder)),
            "Sealed original or verification copy changed",
        )
    return dict(
        raw,
        original_worker_error=raw["worker_error"],
        worker_error=None,
        restored=True,
        score_count=proof["new_count"],
        postclose=digest(proof),
    )


def validate(log, job, raw, *, extended=False):
    from behavior import attach as behavior
    from comtax import activity, scoring
    from ops.lineage import expense

    log.quick_check()
    [(aid, lane, run, attempt)] = log.attempts()
    require(
        (aid, lane, run, attempt) == (raw["audit"]["aid"], "study", job["run"], 1), "Wrong attempt"
    )
    tx = log.trace(aid)
    require(tx[-1]["kind"] == "finish" and tx[-2]["kind"] == "grade", "No sealed grade")
    meta = tx[0]["payload"]["meta"]
    require(all(meta.get(k) == v for k, v in job["metadata"].items()), "Wrong job")
    require(
        inspect(log, aid) == raw["audit"] and expense(log, lane, run) == raw["cost"],
        "Audit mismatch",
    )
    original = attach_metrics(log, aid) + scoring.attach(log, aid)
    require(len(set(original)) == raw["score_count"], "Missing original metrics")
    if extended:
        original += activity.attach(log, aid) + behavior(log, aid)
    stored = log.scores(aid)
    require(sorted(original) == sorted(s["id"] for s in stored), "Unaccounted grade")
    return tx, stored


def recover(folder):
    """Explicit one-attempt repair. No generation, new grade or score selection."""
    from behavior import attach as behavior
    from comtax import activity

    folder = Path(folder)
    require(not folder.is_symlink() and not evidence_names(folder), "Use untouched evidence")
    raw = json.loads((folder / "receipt.json").read_bytes())
    eligible(raw, folder.name)
    job = json.loads((folder / "job.json").read_bytes())
    row = validate_job(job)
    require(
        job["lane"] == "study" and job["run"] == folder.name and row["method"] == "solver",
        "Not an independent solve",
    )
    original = folder / "copy.sqlite"
    src_hash = file_hash(original)
    with TemporaryDirectory(dir=folder) as temp:
        target = Path(temp) / EXTRA[0]
        with (
            Ledger(original, read_only=True) as copy,
            Ledger(folder / "run.sqlite", read_only=True) as live,
        ):
            copy.db.execute("BEGIN")
            live.db.execute("BEGIN")
            tx, scores = validate(copy, job, raw)
            require((tx, scores) == validate(live, job, raw), "Different live record")
            copy.backup(target)
        aid = raw["audit"]["aid"]
        with Ledger(target) as out:
            activity.attach(out, aid)
            behavior(out, aid)
        with Ledger(target, read_only=True) as check:
            after, grades = validate(check, job, raw, extended=True)
            require(
                after == tx and all(s in grades for s in scores) and len(grades) > len(scores),
                "Original events or scores changed",
            )
        require(src_hash == file_hash(original), "Original changed during recovery")
        proof = dict(
            schema=NAME,
            receipt=digest(raw),
            job=digest(job),
            head=raw["audit"]["head"],
            input=src_hash,
            output=file_hash(target),
            run=folder.name,
            new_count=len(grades),
        )
        if deadline_candidate(raw):
            proof["confirmation"] = "offline-replay-only"
        os.chmod(target, 0o600)
        os.link(target, folder / EXTRA[0])
        private_write(folder / EXTRA[1], proof)
    return read_receipt(folder)
