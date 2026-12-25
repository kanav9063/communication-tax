"""Review a named set of matched worker blocks, with all completed jobs in scope.

This uses the actual sealed source files and the native census. Never merge
metadata into a synthetic experiment or edit an earlier grade. A missing record,
an incident and a flagged valid response retain distinct meanings.
"""

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from behavior import attach as check_behavior
from comtax import activity, scoring
from comtax.audit import inspect
from comtax.ledger import digest
from comtax.plan import require, schedule
from comtax.review import census
from comtax.site import private_write
from ops import postclose
from ops.intake import CHANGE, active
from ops.lineage import targets
from ops.packets import SealedJournal, check_job
from study import select


class Shards:
    """Read a multi-database archive one attempt at a time."""

    def __init__(self, root, expected):
        self.journals = {}
        self.receipts = {}
        self.rows = []
        self.missing = []
        self.open = []
        self.current = None
        self.reader = None
        self.parents = {}
        for run in expected:
            folder = root / run
            if not folder.is_dir():
                self.missing.append(run)
                continue
            if not (folder / "receipt.json").is_file():
                self.open.append(run)
                continue
            receipt = check_job(folder, "study")
            with SealedJournal(postclose.database(folder), read_only=True) as log:
                attempts = targets(log, run)
                require(len(attempts) <= 1, "Use the retry review procedure")
                if not attempts:
                    require(not receipt.get("restored"), "Missing events")
                    self.missing.append(run)
                    continue
                [(aid, lane, identity, number)] = attempts
                require(
                    lane == "study"
                    and identity == run
                    and number == 1
                    and aid not in self.journals,
                    "Identity mismatch",
                )
                if len(log.attempts()) > len(attempts):
                    parent = log.attempts()[0][0]
                    self.parents.setdefault(parent, postclose.database(folder))
                self.rows.extend(attempts)
                self.journals[aid] = postclose.database(folder)
                self.receipts[aid] = receipt

    def attempts(self):
        return self.rows

    def __enter__(self):
        return self

    def close(self):
        if self.reader:
            self.reader.db.close()
            self.reader = None
            self.current = None

    def __exit__(self, *args):
        self.close()

    def journal(self, aid):
        if self.current != aid:
            self.close()
            self.reader = SealedJournal(
                self.journals.get(aid) or self.parents[aid], read_only=True
            ).__enter__()
            self.reader.db.execute("BEGIN")
            self.current = aid
        return self.reader

    def trace(self, aid):
        return self.journal(aid).trace(aid)

    def scores(self, aid):
        return self.journal(aid).scores(aid)

    def fetch(self, key):
        return self.reader.fetch(key)


def audit_selection(folder, rows):
    require(rows and all(active(row) for row in rows), "Expected active rows")
    expected = [x["run"] for x in rows]
    source_versions = Counter()
    runtime_versions = Counter()
    original_scores = Counter()
    incidents = []
    with Shards(folder, expected) as files:
        report = census(files, expected)
        for aid, lane, run, number in files.attempts():
            receipt = files.receipts[aid]
            log = files.journal(aid)
            current = inspect(log, aid)
            require(current == receipt.get("audit"), "Different worker result")
            if current["status"] != "complete":
                incidents.append(run)
                continue
            require(
                receipt.get("restored")
                and not receipt.get("grading_error")
                and not receipt.get("worker_error"),
                "Unverified recovery",
            )
            checks = scoring.attach(log, aid) + activity.attach(log, aid) + check_behavior(log, aid)
            scores = log.scores(aid)
            require(
                len(scores) == receipt["score_count"] and len(set(checks)) == len(checks),
                "Incomplete original scores",
            )
            require(
                {s["metric"] for s in scores if s["id"] not in set(checks)}
                == {"ten.message", "ten.all", "ten.joint"},
                "Changed original metric set",
            )
            original_scores.update(s["metric"] for s in scores)
            meta = log.trace(aid)[0]["payload"]["meta"]
            source_versions[meta["git_sha"]] += 1
            runtime_versions[meta["runtime_hash"]] += 1
        report.update(
            change=digest(CHANGE),
            selection=digest(expected),
            incidents=incidents,
            waiting=files.open,
            missing=files.missing,
            programs=dict(source_versions),
            runtime=dict(runtime_versions),
            original_scores=dict(original_scores),
        )
    return report


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs", type=Path)
    p.add_argument("out", type=Path)
    for name in ("worker", "repeat", "offset", "blocks"):
        p.add_argument("--" + name, required=True, type=int)
    for name in ("wave", "setting", "model"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--method", choices=("solver", "conditional"), default="solver")
    args = p.parse_args()
    opts = vars(args).copy()
    root = opts.pop("runs")
    path = opts.pop("out")
    rows = select(schedule(), **opts)
    result = audit_selection(root, rows)
    result["scope"] = opts
    require(not path.exists(), "Existing review")
    private_write(path, result)
    print(
        json.dumps(
            dict(
                counts=result["status"],
                grades=sum(result["original_scores"].values()),
                flags=result["flags"],
                unreviewed=len(result["pending"]),
                versions=result["programs"],
                drift=Counter(v["field"] for v in result["consistency"]["differences"]),
                runtime=result["runtime"],
                incidents=len(result["incidents"]),
                waiting=len(result["waiting"]),
            )
        )
    )


if __name__ == "__main__":
    main()
