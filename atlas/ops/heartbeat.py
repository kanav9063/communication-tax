"""Project four local health snapshots to counts the private dashboard can display.

This is an explicit one-shot operation. The publisher has no access to the
workers. No case ID, host address, message, log line or provider record leaves
the research workspace.
"""

import argparse
import getpass
import json
import sys
from datetime import datetime
from pathlib import Path

from comtax.publish import PrivateMirror, SyncError

WORKERS = (2, 3, 4, 5)
STATES = ("complete", "incomplete", "hold", "running", "queued", "unstarted")


def nonnegative(n):
    if type(n) is not int or n < 0:
        raise ValueError("Expected a non-negative integer")
    return n


def compact(snapshots, plan):
    rows = []
    for worker, report in zip(WORKERS, snapshots, strict=True):
        if report["worker"] != worker or report["plan"] != plan:
            raise ValueError("Unexpected host or roster")
        states = {k: nonnegative(report["states"].get(k, 0)) for k in STATES}
        core = report["primary"]
        usage = report["receipts"]
        if (
            sum(states.values()) != report["assigned"]
            or sum(core.get(k, 0) for k in STATES) != core["assigned"]
        ):
            raise ValueError("Not all assignments accounted for")
        utc = datetime.fromisoformat(report["time"])
        if utc.tzinfo is None:
            raise ValueError("Need a zoned observation")
        row = dict(
            id=worker,
            at=int(utc.timestamp()),
            **states,
            core=core.get("complete", 0),
            primary=core["assigned"],
            slots=report["slots"],
            issues=len(report["problems"]),
            hour=report["recent"].get("60", 0),
            saved=usage.get("replicated", 0),
            receipts=usage.get("closed", 0),
            calls=usage.get("calls", 0),
            unknown=usage.get("unknown", 0),
            cents=round(100 * usage.get("usd", 0)),
            disk=report["disk_gib"],
            memory=report["memory_gib"],
        )
        if "paused" in report:
            if nonnegative(report["paused"]) > states["unstarted"]:
                raise ValueError("Invalid paused count")
            row["paused"] = report["paused"]
        rows.append({k: nonnegative(v) for k, v in row.items()})
    if max(r["at"] for r in rows) - min(r["at"] for r in rows) > 300:
        raise ValueError("Take all four readings together")
    return dict(schema="comtax.workers/1", plan=plan, workers=rows)


def send_once(site, files):
    snapshots = [json.loads(f.read_bytes()) for f in files]
    payload = compact(snapshots, site.request("/api/status")["plan"])
    result = site.request("/api/workers", json.dumps(payload, separators=(",", ":")).encode())
    if site.request("/api/status").get("workers") != payload:
        raise SyncError("Worker report readback mismatch")
    print(
        json.dumps(
            dict(status=result["status"], complete=sum(q["complete"] for q in payload["workers"]))
        )
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshots", type=Path, nargs=4)
    a = p.parse_args()
    try:
        key = (
            getpass.getpass("Private Site credential (hidden) ")
            if sys.stdin.isatty()
            else sys.stdin.readline().strip()
        )
        send_once(PrivateMirror(key), a.snapshots)
    except (ValueError, SyncError, OSError, KeyError, TypeError) as exc:
        sys.exit("Check failed: " + type(exc).__name__)


if __name__ == "__main__":
    main()
