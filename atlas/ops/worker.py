"""Shared noncoding worker boundary. There is no implicit study authorization."""

import os
import re
import subprocess
import time
from pathlib import Path

from comtax.audit import inspect
from comtax.dispatch import endpoints
from comtax.ledger import Ledger, digest
from comtax.plan import ROOT, read, require
from comtax.preflight import ENDPOINTS, inspect_probe
from comtax.provider import connect
from comtax.relay import serve
from comtax.site import private_write
from ops.lineage import expense, targets

ENVIRONMENTS = {
    "published": "tau",
    "revised": "tau",
    "bank": "tau",
    "car": "car",
    "sql": "sql",
    "hil": "sql",
}


def verified_probes(row, folder):
    result = {}
    for key, model in ENDPOINTS.items():
        if model not in endpoints(row):
            continue
        with Ledger(folder / key / "copy.sqlite", read_only=True) as log:
            [(aid, lane, _, _)] = log.attempts()
            report = inspect_probe(log, aid)
            meta = log.trace(aid)[0]["payload"]["meta"]
            require(
                lane == "pilot"
                and meta["config"] == digest(read("transport.json"))
                and report["model"] == key
                and report["completed"]
                and not report["flags"]
                and not report["fixture"],
                "Endpoint needs a fresh passing probe",
            )
            result[model] = digest(report)
    require(set(result) == endpoints(row), "No successful probe for requested endpoint")
    return result


def worker_limits(group, profile="standard"):
    """Only the dialogue environment can opt into the lower host allocation."""
    require(group in set(ENVIRONMENTS.values()), "Unknown runtime")
    if profile == "standard":
        return 2, 10 if group == "car" else 4
    require(profile == "tau-1x2" and group == "tau", "Unsupported resource profile")
    return 1, 2


def worker_command(args, group):
    cores, memory = worker_limits(group, getattr(args, "resource_profile", "standard"))
    require(
        re.fullmatch("codex-[a-z][a-z0-9-]{2,48}-[0-9]+", args.name), "Use an isolated worker name"
    )
    require(re.fullmatch("sha256:[a-f0-9]{64}", args.image), "Immutable container image required")
    require(os.getuid() > 0 and os.getgid() > 0, "Use an unprivileged account")
    mount = args.native.resolve()
    require(mount.is_dir() and args.output.is_dir(), "Missing native or results directory")
    tau = group == "tau"
    runtime = "tau" if tau else "car"
    python = "python3.12" if tau else "python3.11"
    src = "/tau/src" if tau else "/car/repo"
    packages = f"/{runtime}/.venv/lib/{python}/site-packages"
    mounts = [(ROOT.parent, "/project"), (mount, "/" + runtime)]
    if not tau:
        require(args.inputs and args.inputs.is_dir(), "Provide a read-only benchmark installation")
        mounts.append((args.inputs.resolve(), "/inputs"))
    argv = [
        "timeout",
        "-k",
        "8",
        "2400",
        "docker",
        "run",
        "--rm",
        "--pull",
        "never",
        "-i",
        "--network",
        "none",
        "--name",
        args.name,
        "--cpus",
        str(cores),
        "--memory",
        f"{memory}g",
        "--pids-limit",
        "192",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=384m",
        "--log-driver",
        "none",
        "-e",
        f"PYTHONPATH={src}:{packages}:/project/atlas",
        "-e",
        "LITELLM_LOCAL_MODEL_COST_MAP=True",
        "-e",
        "HOME=/tmp",
        "-e",
        "OPENBLAS_NUM_THREADS=1",
    ]
    for path, dst in mounts:
        require(
            not args.output.resolve().is_relative_to(path), "Separate journal from benchmark inputs"
        )
        argv.extend(["-v", f"{path}:{dst}:ro"])
    if args.style:
        require(
            args.style.is_file()
            and Path(os.environ["COMTAX_STYLE_FILE"]).resolve() == args.style.resolve(),
            "Local style file mismatch",
        )
        argv.extend(["-v", f"{args.style.resolve()}:/style:ro", "-e", "COMTAX_STYLE_FILE=/style"])
    argv.extend(
        [
            "-v",
            f"{args.output.resolve()}:/results:rw",
            "-w",
            "/project/atlas",
            args.image,
            f"/{runtime}/bin/{python}",
            "-B",
            "-m",
            "comtax.relay",
            "/results/run.sqlite",
        ]
    )
    return argv


def communicate(cmd, folder, job, limits):
    client = connect(limits)
    try:
        with (
            (folder / "worker.log").open("xb") as err,
            subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err
            ) as proc,
        ):
            try:
                report = serve(proc.stdout, proc.stdin, folder / "run.sqlite", job, client, limits)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=180)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=20)
            require(proc.returncode == 0, "Worker exited without confirmation")
            return report
    finally:
        client.close()


def run_worker(args, cmd, job, limits):
    start = time.monotonic()
    record = None
    problem = None
    try:
        record = communicate(cmd, args.output, job, limits)
    except Exception as exc:
        problem = type(exc).__name__
    summary = dict(
        lane=job["lane"],
        run=args.run,
        elapsed_s=round(time.monotonic() - start, 3),
        worker_error=problem,
    )
    path = args.output / "run.sqlite"
    if path.is_file():
        with Ledger(path) as log:
            if record and record.get("status") == "complete":
                from behavior import attach as behavior
                from comtax.activity import attach as activity

                try:
                    activity(log, record["aid"])
                    behavior(log, record["aid"])
                except Exception as exc:
                    # Failure of a downstream measurement must not discard the native record.
                    summary["grading_error"] = type(exc).__name__
            log.quick_check()
            log.backup(args.output / "copy.sqlite")
        with Ledger(args.output / "copy.sqlite", read_only=True) as log:
            summary["cost"] = expense(log, job["lane"], args.run)
            owned = targets(log, args.run)
            if owned:
                [(aid, lane, run, _)] = owned
                require(run == args.run and lane == job["lane"], "Run identity changed")
                restored = inspect(log, aid)
                summary["restored"] = restored == record
                summary["audit"] = restored
                summary["score_count"] = len(log.scores(aid))
    private_write(args.output / "receipt.json", summary)
    return summary
