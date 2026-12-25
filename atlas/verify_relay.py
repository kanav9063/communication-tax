"""Run one offline process-boundary check against an earlier scripted journal.

The worker command is an operator-controlled wrapper for one resource-limited
container with stdin connected, a private writable journal mount and no network.
"""

import argparse
import json
import os
import subprocess
from collections import Counter
from pathlib import Path

from comtax.audit import inspect
from comtax.banking import same_documents
from comtax.dispatch import job_for
from comtax.ledger import Ledger, digest
from comtax.plan import require
from comtax.relay import serve
from comtax.vertex import visible


class Playback:
    scripted = True

    def __init__(self, events):
        self.requests = [r["payload"] for r in events if r["kind"] == "request"]
        self.responses = [r["payload"] for r in events if r["kind"] == "response"]
        require(self.requests and len(self.requests) == len(self.responses), "Incomplete reference")
        self.index = 0
        self.timing_only = 0
        self.search_ids = (
            {
                e["payload"]["tool_id"]
                for e in events
                if e["kind"] == "tool_call" and e["payload"]["name"] == "KB_search"
            }
            if events[0]["payload"]["meta"]["assignment"]["setting"] == "bank"
            else set()
        )

    def post(self, model, body):
        expected = self.requests[self.index]
        require(expected["model"] == model, "Replayed adapter changed model")
        if digest(expected["body"]["payload"]) != digest(visible(body)):
            require(
                same_documents(expected["body"]["payload"], visible(body), self.search_ids),
                "Replayed adapter sent a different request",
            )
            self.timing_only += 1
        self.index += 1
        return self.responses[self.index - 1]["raw"]


def check(source, run, out, cmd):
    os.umask(0o077)
    with Ledger(source, read_only=True) as old:
        aid = "fixture:" + run + ":1"
        tx = old.trace(aid)
        require(tx[0]["payload"]["lane"] == "fixture", "Only a scripted receipt can be replayed")
        baseline = inspect(old, aid)
        require(baseline["status"] == "complete", "Invalid scripting source")
    client = Playback(tx)
    job = job_for(run, "fixture", dict(source="independent scripted adapter replay"))
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    limits = Counter(r["model"] for r in client.requests)
    journal = out / "run.sqlite"
    with (
        (out / "worker.log").open("xb") as err,
        subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err) as proc,
    ):
        try:
            report = serve(proc.stdout, proc.stdin, journal, job, client, limits)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        require(proc.returncode == 0, "Worker error")
    require(client.index == len(client.requests), "Missing final calls")
    for field in (
        "status",
        "run",
        "outcome",
        "calls",
        "tools",
        "usage",
        "communication",
        "reasoning",
    ):
        require(baseline[field] == report[field], "Disagreement on " + field)
    with Ledger(journal, read_only=True) as closed:
        require(inspect(closed, aid) == report, "Reopen result mismatch")
        require(len(closed.scores(aid)) == 10, "Score count mismatch")
    result = dict(
        run=run,
        calls=report["calls"],
        requests=client.index,
        tools=report["tools"],
        timing_only=client.timing_only,
        restored_scores=10,
        external_calls=0,
    )
    (out / "receipt.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("run")
    p.add_argument("out", type=Path)
    p.add_argument("cmd", nargs=argparse.REMAINDER)
    a = p.parse_args()
    print(check(a.source, a.run, a.out, a.cmd))
