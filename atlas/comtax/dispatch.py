"""Process one scheduled attempt. Never choose a task based on a previous reward.

The caller supplies the authority, connection and private journal. There is no
default model, no automatic retry and no implicit permission to launch a wave.
"""

from pathlib import Path

from .analysis import attach_metrics
from .audit import inspect
from .derive import derive
from .identity import expected
from .plan import MODELS, STUDY, by_id, require
from .release import code_receipt, validate
from .routing import plan_hash
from .scoring import attach
from .vertex import Transport


def endpoints(row):
    return (
        {MODELS[row["model"]]["endpoint"], STUDY["simulator"]["endpoint"]}
        if row["method"] == "solver"
        and row["setting"] in ("published", "revised", "bank", "car", "dialogue", "hil")
        else {MODELS[row["model"]]["endpoint"]}
    )


def job_for(run, lane, metadata, attempt=1, parent=None):
    """The host binds a single request before the worker loads any task."""
    row = by_id(run)
    require(lane in ("fixture", "pilot", "study"), "Unsupported lane")
    require(type(attempt) is int and attempt > 0, "Invalid attempt")
    if row["method"] == "conditional":
        require(
            type(parent) is str
            and parent.startswith(lane + ":" + row["parent"] + ":")
            and parent.rsplit(":", 1)[1].isdigit(),
            "Derived run requires a matching private parent",
        )
    else:
        require(parent is None, "No inherited grade on a solver episode")
    require(type(metadata) is dict, "Missing attempt metadata")
    if lane == "study":
        validate(row, metadata, setup=True)
    if lane == "pilot":
        require(
            metadata.get("approval_id")
            and metadata.get("benchmark_rev")
            and metadata.get("image_digest")
            and metadata.get("git_sha"),
            "Pilot needs a decision and environment record",
        )
    return dict(
        schema="comtax.dispatch/1",
        run=run,
        plan=plan_hash(),
        runtime=code_receipt(),
        task=expected(row),
        lane=lane,
        metadata=metadata,
        attempt=attempt,
        parent=parent,
    )


def validate_job(job):
    fields = {k: job[k] for k in ("run", "lane", "metadata", "attempt", "parent")}
    require(job_for(**fields) == job, "Worker checkout, task, or generation changed")
    return by_id(job["run"])


def execute(log, job, connection, *, inputs=None, car_mock=None, repository=None):
    row = validate_job(job)
    require(
        (job["lane"] == "fixture") is connection.scripted, "Provider and evidence lane disagree"
    )
    lane = job["lane"]
    s = row["setting"]
    meta = {
        **job["metadata"],
        "dispatch": job["schema"],
        "runtime_hash": job["runtime"],
        "pinned_problem": job["task"],
    }
    common = (log, row, Transport(connection), meta)
    kwargs = dict(lane=lane, attempt=job["attempt"])
    if row["method"] == "conditional":
        parent = inspect(log, job["parent"])
        require(parent["status"] == "complete", "The attached baseline failed verification")
        aid = derive(*common, parent_aid=job["parent"], **kwargs)
    elif s in ("published", "revised", "bank"):
        from .adapters.tau import run

        aid = run(*common, **kwargs)
    elif s in ("hil", "sql"):
        from .adapters.sql import run

        aid = run(*common, root=Path(inputs), **kwargs)
    elif s == "car":
        from .adapters.car import run

        aid = run(*common, root=Path(inputs), mock=Path(car_mock), **kwargs)
    else:
        from .adapters.swe import run

        require(
            repository and len(repository) == 2,
            "A working checkout and independent grade are required",
        )
        workspace, evaluator = repository
        aid = run(*common, root=Path(inputs), workspace=workspace, evaluator=evaluator, **kwargs)
    require(aid == f"{lane}:{row['run']}:{job['attempt']}", "The worker returned another job")
    result = inspect(log, aid)
    require(result["status"] == "complete", "Inspect the attempt before scoring")
    attach_metrics(log, aid)
    attach(log, aid)
    result = inspect(log, aid)
    require(result["status"] == "complete", "Completed grade failed replay")
    return result
