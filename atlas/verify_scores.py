"""Rescore copies of archived scripted cases, preserving all previous score IDs."""

import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.analysis import attach_metrics
from comtax.ledger import Ledger
from comtax.plan import require
from comtax.scoring import LABELS, attach, version
from comtax.site import private_write


def check(db, count):
    for aid, lane, run, _ in db.attempts():
        require(lane == "fixture", "Scripted cases only")
        tx = db.trace(aid)
        require(tx[-1]["kind"] == "finish", "Unfinished scripted input")
        previous = {x["id"]: x for x in db.scores(aid)}
        attach_metrics(db, aid)
        attach(db, aid)
        after = {x["id"]: x for x in db.scores(aid)}
        require(all(after[k] == v for k, v in previous.items()), "Prior grades changed")
        require(tx == db.trace(aid), "Regrade changed the original conversation")
        count["existing"] += len(previous)
        count["subjects"] += 1
        count["added"] += len(after) - len(previous)
        current = {(x["metric"], x["version"]): x for x in after.values()}
        for m in LABELS:
            now = current[m, version(m)]
            if m.startswith("script.") and (m, "1") in current:
                before = current[m, "1"]
                count["legacy_compared"] += 1
                count["different_values"] += int(now["value"] != before["value"])
                count["different_evidence"] += int(now["evidence"] != before["evidence"])
        yield aid, tx[-1]["hash"], sorted(after)


def run(paths, out):
    count = Counter()
    with TemporaryDirectory(dir=out.parent) as tmp:
        for i, p in enumerate(paths):
            target = Path(tmp) / str(i)
            with Ledger(p, read_only=True) as db:
                db.backup(target)
            with Ledger(target) as db:
                old = list(check(db, count))
            with Ledger(target, read_only=True) as db:
                again = Counter()
                new = list(check(db, again))
                require(
                    old == new and not again["added"],
                    "Saved grades or evidence changed after reopen",
                )
                count["reopened"] += len(new)
    result = dict(
        counts=dict(count),
        scope="Rescored copies of finished scripted journals and reopened them read only. Any historical script scores retain their original version and evidence.",
        live_calls=0,
    )
    private_write(out, result)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("journals", type=Path, nargs="+")
    opts = p.parse_args()
    print(run(opts.journals, opts.out))
