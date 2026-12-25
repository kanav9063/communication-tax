"""Exercise the complete assignment list locally with scripted replies.

Partitions represent worker destinations. This command never contacts those workers,
downloads data, or calls a model. Benchmark adapters are checked separately.
"""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import monotonic

from comtax.analysis import attach_metrics
from comtax.audit import inspect
from comtax.custody import snapshot, verify_copy
from comtax.fixture import demo
from comtax.ledger import Ledger, digest
from comtax.placement import validate_map, worker_for
from comtax.plan import TASKS, by_id, cells, episode, require, schedule


def cohort(row, shards):
    k = (row["model"], row["setting"], row["task"], row["repeat"])
    return worker_for(row), int(digest(k)[:8], 16) % shards


def create(info):
    path, keys, ix = info
    started = monotonic()
    stats = Counter()
    with Ledger(path) as journal:
        for i, k in enumerate(keys):
            r = by_id(k)
            aid = demo(journal, r)
            attach_metrics(journal, aid)
            checked = inspect(journal, aid)
            require(checked["status"] == "complete", "Bad fixture trace " + k)
            stats["attempts"] += 1
            stats[r["method"]] += 1
            stats["events"] += checked["events"]
            stats["tools"] += checked["tools"]
            stats["edits"] += checked["calls"].get("communicator", 0)
            stats["scores"] += len(journal.scores(aid))
            if (i + 1) % 1000 == 0:
                print("slot", ix, "durable", i + 1, "of", len(keys), flush=True)
        require(
            [k for _, lane, k, n in journal.attempts() if lane == "fixture" and n == 1] == keys,
            "Trace order changed",
        )
    print("slot", ix, "saved", len(keys), "in", round(monotonic() - started, 1), "s", flush=True)
    return stats


def restore(info):
    path, keys, ix = info
    with Ledger(path, read_only=True) as source:
        dest = path.with_suffix(".copy")
        snapshot(source, dest)
    record = verify_copy(dest)
    require(
        not record["unresolved"] and record["counts"]["sealed"] == len(keys), "Broken cold copy"
    )
    print("slot", ix, "checked cold restore", len(keys), flush=True)
    return record["counts"]


def run(root, scope, shards, workers):
    started = monotonic()
    require(1 <= shards <= 12 and 1 <= workers <= 16, "Invalid concurrency")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    if scope == "all":
        cases = list(schedule())
        require(validate_map(cases) == 100856, "Assignment drift")
    elif scope == "cells":
        cases = [
            episode(x["setting"], x["model"], x["arm"], TASKS[x["setting"]][0], 1) for x in cells()
        ]
    else:
        cases = [episode("published", "gemma", "cap10-silent", "T001", 1)]
    divisions = defaultdict(list)
    for r in cases:
        divisions[cohort(r, shards)].append(r["run"])
    tasks = [
        (root / f"split-{i}-{j}.sqlite", rows, f"{i}-{j}")
        for (i, j), rows in sorted(divisions.items())
    ]
    counts = Counter()
    cold = Counter()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for receipt in pool.map(create, tasks):
            counts.update(receipt)
        mid = monotonic()
        for receipt in pool.map(restore, tasks):
            cold.update(receipt)
    require(
        cold["sealed"] == counts["attempts"] == len(cases) == len(set(r["run"] for r in cases)),
        "Missing or extra traces",
    )
    for key in ["attempts", "scores", "events"]:
        require(cold[key] == counts[key], "Counts differ on restore")
    require(counts["scores"] == len(cases) * 3, "Missing scores")
    result = dict(
        scope=scope,
        local_only=True,
        scripted=True,
        provider_calls=0,
        **counts,
        verified=cold["sealed"],
        processes=workers,
        shards=len(tasks),
        write_seconds=round(mid - started, 2),
        restore_seconds=round(monotonic() - mid, 2),
        bytes=sum(path.stat().st_size for path, _, _ in tasks),
        task_order=digest([r["run"] for r in cases]),
    )
    (root / "receipt.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--scope", default="one", choices=["one", "cells", "all"])
    p.add_argument("--shards", type=int, default=1)
    p.add_argument("--workers", type=int, default=1)
    args = p.parse_args()
    run(**vars(args))
