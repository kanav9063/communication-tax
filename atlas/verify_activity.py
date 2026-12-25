"""Regrade a copy of scripted adapter logs. Keep the originals read-only."""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax.activity import attach, describe
from comtax.audit import inspect
from comtax.ledger import Ledger, digest
from comtax.plan import require


def check(folder, sources):
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    results = Counter()
    by_source = {}
    for index, source in enumerate(sources):
        target = folder / (str(index) + ".sqlite")
        with Ledger(source, read_only=True) as original:
            original.backup(target)
        seen = {}
        with Ledger(target) as log:
            for aid, lane, _, _ in log.attempts():
                require(lane == "fixture", "Use scripted records only")
                tx = log.trace(aid)
                before = log.scores(aid)
                require(inspect(log, aid)["status"] == "complete", "Bad source")
                row = tx[0]["payload"]["meta"]["assignment"]
                name = row["setting"]
                ids = attach(log, aid)
                require(
                    len(ids) == len(describe(tx))
                    and len(log.scores(aid)) == len(ids) + len(before),
                    "Not a fresh assessment",
                )
                require(
                    bool(ids) == (row["method"] == "solver"), "Missing or misattributed diagnostics"
                )
                seen[aid] = [tx[-1]["hash"], ids, [v["id"] for v in before]]
                by_source[name] = by_source.get(name, 0) + 1
                results["attempts"] += 1
                results["scored"] += bool(ids)
                results["conditional"] += not ids
                results["new_scores"] += len(ids)
                results["old_scores"] += len(before)
        with Ledger(target) as log:
            log.quick_check()
            for aid, (head, ids, prior) in seen.items():
                require(log.trace(aid)[-1]["hash"] == head, "Changed events")
                require(attach(log, aid) == ids, "New score on repeat")
                saved = log.scores(aid)
                require(
                    sorted(x["id"] for x in saved) == sorted(ids + prior),
                    "Existing score overwritten",
                )
                require(all(x["head"] == head for x in saved), "Score without source")
                results["reopened"] += 1
        with Ledger(source, read_only=True) as log:
            require(
                all(
                    log.trace(a)[-1]["hash"] == t[0]
                    and sorted(s["id"] for s in log.scores(a)) == sorted(t[2])
                    for a, t in seen.items()
                ),
                "Source changed",
            )
    summary = dict(
        scope="Write, reopen and repeat action diagnostics on copies. Includes scripted checkouts. Counts measure storage and event attribution, not model success.",
        by_setting=by_source,
        counts=dict(results),
    )
    summary["receipt"] = digest(summary)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(summary["counts"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("sources", nargs="+", type=Path)
    a = p.parse_args()
    check(a.out, a.sources)
