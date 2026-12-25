"""Publish one full-roster audit as numeric counts. No task text leaves the machine."""

import argparse
import getpass
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from comtax.publish import PrivateMirror, SyncError

STATES = ("closed", "incomplete", "hold", "open", "unstarted")
# Must match the order in web/coverage.js. Several cells can share a gate.
REASONS = (
    "bank",
    "car",
    "access",
    "editor",
    "verified_image",
    "pro_image",
    "verified_gate",
    "dialogue_gate",
    "opening_gate",
    "pro_gate",
    "parent",
)


def required(value, message):
    if not value:
        raise ValueError(message)


def compact(catalog, snapshots, holds):
    """Require exactly one status and at most one primary obstacle per ID."""
    by_run = {}
    for cause, ids in holds.items():
        required(cause in REASONS and isinstance(ids, list), "Unknown hold column")
        for name in ids:
            required(name not in by_run, "Duplicate hold")
            by_run[name] = len(STATES) + REASONS.index(cause)
    seen = set()
    at = []
    scope = catalog["checks"]["enrollment"]
    retired = set(scope["change"]["retired"])
    active = [c for c in catalog["cells"] if c["arm"] not in retired]
    required(len(active) == scope["cells"], "Wrong active cells")
    buckets = {c["cell"]: [0] * (len(STATES) + len(REASONS)) for c in active}
    expected = {}
    for cell in active:
        prefix = cell["cell"]
        table = catalog["blocks"][cell["setting"] + "." + cell["model"]]
        required(len(table) == cell["n"], "Task count mismatch")
        for i, pair in enumerate(table, 1):
            required(len(pair) == catalog["study"]["repeats"], "Repeat count mismatch")
            for repeat, worker in enumerate(pair, 1):
                expected[f"{prefix}.{i:03d}.{repeat}"] = int(worker)
    required(len(snapshots) == 4, "Need all workers")
    for worker, report in enumerate(snapshots, 2):
        required(
            report["worker"] == worker
            and report["plan"] == catalog["plan"]
            and report["change"] == catalog["checks"]["enrollment"]["change_hash"],
            "Wrong roster or order",
        )
        stamp = datetime.fromisoformat(report["utc"])
        required(stamp.tzinfo is not None, "Need a zoned timestamp")
        at.append(int(stamp.timestamp()))
        counts = Counter()
        for key, row in report["records"].items():
            required(expected.get(key) == worker and key not in seen, "Unexpected record")
            seen.add(key)
            state = row["status"]
            counts[state] += 1
            column = STATES.index(state)
            if key in by_run:
                required(state == "unstarted", "Started work cannot be an untouched hold")
                column = by_run.pop(key)
            buckets[key.rsplit(".", 2)[0]][column] += 1
        required(counts == report["counts"], "Worker totals differ")
    required(not by_run and len(seen) == len(expected), "Incomplete reconciliation")
    required(max(at) - min(at) <= 600, "Snapshots too far apart")
    required(len(seen) == scope["records"], "Wrong number of assignments")
    return dict(
        schema="comtax.coverage/1",
        plan=catalog["plan"],
        change=scope["change_hash"],
        at=at,
        cells=buckets,
    )


def send_once(site, root):
    catalog = site.request("/catalog.json")
    reports = [json.loads((root / f"vm{i}.json").read_bytes()) for i in range(2, 6)]
    holds = json.loads((root / "obstacles.json").read_bytes())
    projection = compact(catalog, reports, holds)
    saved = site.request("/api/coverage", json.dumps(projection, separators=(",", ":")).encode())
    if site.request("/api/status").get("coverage") != projection:
        raise SyncError("Coverage readback mismatch")
    print(
        json.dumps(
            dict(
                status=saved["status"],
                counts=[sum(col) for col in zip(*projection["cells"].values(), strict=True)],
            )
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    args = parser.parse_args()
    try:
        key = (
            getpass.getpass("Private Site credential (hidden) ")
            if sys.stdin.isatty()
            else sys.stdin.readline().strip()
        )
        send_once(PrivateMirror(key), args.audit)
    except (ValueError, SyncError, OSError, KeyError, TypeError) as exc:
        sys.exit("Check failed: " + type(exc).__name__)


if __name__ == "__main__":
    main()
