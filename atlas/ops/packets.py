"""Check closed worker copies and export compact, text-free packets for the private Site.

Read these from an independently verified backup. Keep optional diagnostic backfills in
a stable, private grading folder so running this command twice preserves score IDs.
The original database never gets opened for writing. Failed attempts stay visible.
"""

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

from behavior import attach as behavior
from comtax import activity, scoring
from comtax.custody import inventory
from comtax.ledger import Ledger, digest, wire
from comtax.plan import by_id, require
from comtax.site import SCHEMA, plan_hash, private_write, sample
from evaluation.secondary import attach as secondary
from ops import postclose
from ops.lineage import targets


class SealedJournal(Ledger):
    """Verify a closed trace once for this file handle during sidecar scoring.

    A grade appends to the scores table only. The original attempt and its events
    are immutable. Reopen for final export and verify the chain again. Never use
    this view with a running worker.
    """

    def __enter__(self):
        self._verified = {}
        return self

    def trace(self, aid):
        if aid not in self._verified:
            rows = super().trace(aid)
            require(rows[-1]["kind"] in ("finish", "failure", "aborted"), "Unsealed attempt")
            self._verified[aid] = rows
        return self._verified[aid]

    def _event(self, *args, **kwargs):
        raise PermissionError("Scoring copies cannot record new trace events")


def safe_labels(row):
    """Unparseable generated tool identifiers can contain arbitrary model text.

    Keep the original in the ledger and a stable pseudonym in the closed Site
    projection. Never change an event ID, dispatch, measured status or grade.
    """
    for entry in row["events"]:
        if "tool" in entry:
            name = entry["tool"]
            if (
                not isinstance(name, str)
                or ".." in name
                or not re.fullmatch(r"[a-zA-Z0-9_./:-]{1,96}", name)
            ):
                entry["tool"] = "malformed-tool/" + digest(name)
    return row


def check_job(folder, lane):
    job = json.loads((folder / "job.json").read_bytes())
    receipt = postclose.read_receipt(folder)
    require(job["lane"] == receipt["lane"] == lane, "Lane mismatch")
    require(job["run"] == receipt["run"] == folder.name, "Identity mismatch")
    require(job["plan"] == plan_hash(), "Manifest changed")
    return receipt


def scoring_copy(source, path, run):
    """Add newer grades to an isolated copy, preserving the original evidence."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        source.backup(path)
    with SealedJournal(path) as working:
        require(working.attempts() == source.attempts(), "Attempt identity changed")
        for aid, *_ in targets(source, run):
            require(working.trace(aid) == source.trace(aid), "Different attempt history")
            saved = {s["id"] for s in working.scores(aid)}
            require(all(s["id"] in saved for s in source.scores(aid)), "Original score lost")
            scoring.attach(working, aid)
            activity.attach(working, aid)
            behavior(working, aid)
            secondary(working, aid)


def checked_rows(folder, lane, backfills=None):
    receipt = check_job(folder, lane)
    src = postclose.database(folder)
    with SealedJournal(src, read_only=True) as source:
        source.db.execute("BEGIN")
        record = inventory(source, validate=False)
        attempts = targets(source, folder.name)
        require(len(source.attempts()) == record["counts"]["sealed"], "Unsealed backup")
        if not attempts:
            # A worker can fail in setup before the very first action.
            require(not receipt.get("restored"), "Empty record marked as restored")
            return []
        for _, mode, run, _ in attempts:
            require(mode == lane and run == folder.name, "Unexpected job in database")
        if backfills and receipt.get("audit", {}).get("status") == "complete":
            if lane == "study":
                # Verify original grades on the immutable backup before any work copy.
                for aid, *_ in attempts:
                    scoring.attach(source, aid)
                    activity.attach(source, aid)
                    behavior(source, aid)
                    require(
                        len(source.scores(aid)) == receipt["score_count"], "Original score count"
                    )
            src = backfills / lane / (folder.name + ".sqlite")
            scoring_copy(source, src, folder.name)
    with SealedJournal(src, read_only=True) as log:
        log.db.execute("BEGIN")
        results = []
        for aid, _, run, _ in attempts:
            row = safe_labels(sample(log, aid))
            require(row["run"] == run, "Run changed")
            if row["status"] == "complete" and lane == "study":
                require(
                    receipt.get("restored") and not receipt.get("grading_error"),
                    "Unverified result",
                )
                # On a read-only database a missing grade is also an error.
                scoring.attach(log, aid)
                activity.attach(log, aid)
                behavior(log, aid)
            if backfills and row["status"] == "complete":
                secondary(log, aid)
            results.append(row)
        proof = receipt.get("audit", {})
        if proof.get("head"):
            require(results[-1]["head"] == proof["head"], "Receipt mismatch")
        if lane == "study":
            require(results[-1]["status"] == proof.get("status"), "Study status drift")
        return results


def export(folders, lane, dest, *, backfills=None):
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    tally = Counter()
    pending = {}
    sizes = Counter()

    def flush(cell):
        packet = dict(schema=SCHEMA, plan=plan_hash(), lane=lane, cell=cell, rows=pending.pop(cell))
        private_write(dest / (cell + "." + digest(packet) + ".json"), packet)
        sizes[cell] = 0
        tally["files"] += 1

    seen = set()
    for folder in sorted(folders):
        require(folder.name not in seen, "Duplicate folder")
        seen.add(folder.name)
        rows = checked_rows(folder, lane, backfills)
        if not rows:
            tally["prestart"] += 1
        for row in rows:
            cell = by_id(row["run"])["cell"]
            size = len(wire(row))
            if cell in pending and (len(pending[cell]) >= 24 or sizes[cell] + size > 850000):
                flush(cell)
            pending.setdefault(cell, []).append(row)
            sizes[cell] += size
            tally[row["status"]] += 1
            tally["scores"] += len(row["scores"])
    for cell in sorted(pending):
        flush(cell)
    require(seen, "No closed worker receipts")
    return dict(tally)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("lane", choices=["pilot", "study"])
    p.add_argument("source", type=Path, help="Private backup with one subfolder per trial")
    p.add_argument("output", type=Path, help="New empty path outside the repository")
    p.add_argument(
        "--backfills", type=Path, help="Stable private scoring copies, separated by lane"
    )
    a = p.parse_args()
    folders = [v.parent for v in a.source.glob("*/receipt.json")]
    print(json.dumps(export(folders, a.lane, a.output, backfills=a.backfills)))


if __name__ == "__main__":
    main()
