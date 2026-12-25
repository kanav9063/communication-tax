"""Compare the exact pending IDs and selection reasons across the two fixture audit paths."""

import argparse
import json
from pathlib import Path

from comtax.ledger import digest
from comtax.plan import cells, require
from comtax.site import private_write


def compare(joint, batches):
    def read(f):
        return json.loads(f.read_bytes())

    report = read(joint / "combined" / "census.json")
    summary = read(joint / "summary.json")
    base = read(batches / "receipt.json")
    require(
        summary["setting"] == "all" and report["lane"] == "fixture" and base["all_batches"],
        "Fixture scope differs",
    )
    names = sorted({c["wave"] + "-" + c["model"] for c in cells()})
    queue = {}
    for n in names:
        part = read(batches / n / "census.json")
        require(
            part["lane"] == "fixture" and not queue.keys() & part["queue"].keys(),
            "Duplicate selection",
        )
        require(part["consistency"]["consistent"], "Per-model environment change")
        queue.update(part["queue"])
    extra = set(queue) - set(report["queue"])
    missing = set(report["queue"]) - set(queue)
    reasons = sum(queue[k] != report["queue"][k] for k in queue.keys() & report["queue"].keys())
    require(
        not extra and not missing and not reasons,
        f"Queue mismatch. {len(extra)} in separate batches, {len(missing)} only in joint review, {reasons} different reasons",
    )
    require(
        len(queue) == summary["required"] == base["required"]
        and summary["assigned"] == base["assigned"],
        "Different assignment counts",
    )
    return dict(
        **summary, groups=len(names), queue_digest=digest(queue), changed_ids=0, changed_reasons=0
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("joint", "batches", "output"):
        p.add_argument(arg, type=Path)
    a = p.parse_args()
    result = compare(a.joint, a.batches)
    private_write(a.output, result)
    print(result)
