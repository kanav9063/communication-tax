"""Trusted process for qualified coding tasks. Receives one job on a checked pipe.

Model commands only run in the short-lived, unprivileged offline Box created by
run_one. No shell or provider client runs here. The evaluator gets a fresh Box
after the solver's diff is sealed.
"""

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from comtax.checkout import Config
from comtax.dispatch import execute, validate_job
from comtax.ledger import Ledger
from comtax.plan import require
from comtax.relay import Pipe, receive, send
from comtax.repository import run_one


def profile(path, number):
    config = replace(Config(**json.loads(path.read_bytes())), number=number)
    config.check()
    return config


def run(args, source, out):
    job = receive(source)
    row = validate_job(job)
    require(
        row["method"] in ("solver", "conditional")
        and row["setting"] in {"verified", "opening", "pro", "dialogue"},
        "A repository solver is required",
    )
    client = Pipe(source, out, job["lane"] == "fixture")
    cfg = profile(args.config, args.number)
    with Ledger(args.output / "run.sqlite") as log:
        if row["method"] == "conditional":
            require(
                job["parent"]
                and job["lane"] == "study"
                and len(log.attempts()) == 1
                and log.attempts()[0][0] == job["parent"],
                "Unverified final-only source",
            )
            receipt = execute(log, job, client)
        else:
            require(not log.attempts(), "Controller output exists")
            receipt = run_one(log, job, client, args.inputs, cfg, args.output, args.controls)
        send(out, dict(kind="done", aid=receipt["aid"], head=receipt["head"]))


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ["inputs", "config", "controls", "output"]:
        cli.add_argument(key, type=Path)
    cli.add_argument("number", type=int)
    args = cli.parse_args()
    with os.fdopen(os.dup(1), "wb") as out:
        os.dup2(2, 1)
        try:
            run(args, sys.stdin.buffer, out)
        except Exception as exc:
            send(out, dict(kind="stopped", error=type(exc).__name__))
            raise


if __name__ == "__main__":
    main()
