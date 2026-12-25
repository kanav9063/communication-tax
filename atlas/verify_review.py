"""Rebuild one or more model rosters from the cold offline fixture shards.
No calls, edits to the input journals, or human approvals. Negative tests remove
a shard and duplicate a shard in the input list to exercise real loader checks.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax.inspect_batch import complete_batch, roster
from comtax.plan import cells, require
from comtax.site import private_write


def verify(folder, work, all_batches=False):
    files = sorted(folder.glob("split-*-*.sqlite"))
    require(len(files) > 1, "Use the full scripted load run, not study journals")
    work.mkdir(mode=0o700, exist_ok=False)
    checks = {}
    pairs = (
        sorted(set((c["wave"], c["model"]) for c in cells())) if all_batches else [("P1", "opus")]
    )
    checks = dict(
        scope="Complete offline fixture journals, no human ratings and no model calls.",
        batches=[],
        shards=len(files),
        all_batches=all_batches,
    )
    for wave, model in pairs:
        batch = f"{wave}-{model}"
        print("Census", batch, flush=True)
        spec = roster(model=model, wave=wave)
        manifest = work / (batch + ".json")
        private_write(manifest, spec)
        out = work / batch
        proof = complete_batch(files, manifest, out, "fixture")
        report = json.loads((out / "census.json").read_bytes())
        index = json.loads((out / "ticket-index.json").read_bytes())
        require(
            proof["missing"] == 0 and not proof["review_complete"] and proof["reviewed"] == 0,
            "Incorrect approval state",
        )
        require(
            len(spec["runs"]) == report["status"]["complete"]
            and not report["quarantined"]
            and not report["unplanned"],
            "Roster discrepancy",
        )
        require(
            set(report["pending"]) == set(report["queue"]) and len(report["pending"]) > 0,
            "Unreviewed samples hidden",
        )
        for ticket, ref in index.items():
            data = json.loads((out / "blind" / (ticket + ".json")).read_bytes())
            require(
                set(data) == {"ticket", "rubric", "messages", "data_warning"}
                and data["ticket"] == ticket,
                "Review packet drift",
            )
            require(
                all(set(e) == {"who", "seq", "text"} for e in data["messages"]),
                "Private metadata in review packet",
            )
            require(
                ref["aid"] in report["queue"] and ref["aid"] not in json.dumps(data),
                "Lost blinding",
            )
        drift = report["consistency"]
        require(
            drift["completed"] == len(spec["runs"])
            and drift["consistent"]
            and not drift["differences"],
            "Unmatched inputs or service versions",
        )
        reviews = Counter(t["metric"] for t in index.values())
        checks["batches"].append(
            dict(
                wave=wave,
                model=model,
                assigned=len(spec["runs"]),
                missing=proof["missing"],
                review_required=proof["required"],
                review_complete=proof["review_complete"],
                packets=dict(reviews),
                drift_checked=drift["completed"],
                differences=len(drift["differences"]),
                roster=proof["roster"],
            )
        )
        if batch == "P1-opus":
            partial = complete_batch(files[1:], manifest, work / "missing", "fixture")
            require(
                partial["missing"] > 0 and not partial["review_complete"], "Missing shard passed"
            )
            checks["missing_detected"] = partial["missing"]
            try:
                complete_batch([*files, files[0]], manifest, work / "duplicate", "fixture")
            except ValueError as exc:
                require("duplicate or split retry chain" in str(exc), "Unexpected failure")
            else:
                raise ValueError("Duplicate shard accepted")
            checks["duplicate_rejected"] = True
    checks["assigned"] = sum(b["assigned"] for b in checks["batches"])
    checks["required"] = sum(b["review_required"] for b in checks["batches"])
    if all_batches:
        require(checks["assigned"] == 100856, "Release size")
    private_write(work / "receipt.json", checks)
    print(json.dumps(checks))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("work", type=Path)
    p.add_argument("--all", action="store_true")
    a = p.parse_args()
    verify(a.folder, a.work, a.all)
