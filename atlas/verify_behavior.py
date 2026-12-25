"""Regrade independent copies of scripted attempts without contacting a provider."""

from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from behavior import LABELS, attach, describe
from comtax.ledger import Ledger, digest
from comtax.plan import require
from comtax.site import private_write


def run(sources):
    totals = Counter()
    by_setting = Counter()
    with TemporaryDirectory() as root:
        for index, db in enumerate(sources):
            replica = Path(root) / f"copy-{index}.sqlite"
            with Ledger(db, read_only=True) as old:
                old.backup(replica)
            with Ledger(replica) as log:
                for aid, lane, _, _ in log.attempts():
                    require(lane == "fixture", "Scripted inputs only")
                    tx = log.trace(aid)
                    require(tx[-1]["kind"] == "finish", "Incomplete fixture")
                    expected = describe(log, tx, strict=True)
                    if not expected:
                        totals["excluded_edits"] += 1
                        continue
                    ids = attach(log, aid)
                    require(
                        len(ids) == len(expected) and ids == attach(log, aid),
                        "Grade replay changed",
                    )
                    require(log.trace(aid) == tx, "Regrading changed a source")
                    by_setting[tx[0]["payload"]["meta"]["assignment"]["setting"]] += 1
                    totals["attempts"] += 1
                    totals["scores"] += len(ids)
                    totals["state_pairs"] += sum(e["kind"] == "state" for e in tx)
                    totals["missing"] += sum(v["value"] is None for v in expected.values())
                log.quick_check()
    return dict(
        counts=dict(totals),
        settings=dict(by_setting),
        metrics=len(LABELS),
        rules=digest(LABELS),
        scope="Regraded restored copies of scripted attempts twice. No model calls. Scripted repository workspaces cannot attest to test execution. Null includes metrics without an applicable opportunity.",
    )


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("journals", nargs="+", type=Path)
    args = p.parse_args()
    record = run(args.journals)
    private_write(args.output, record)
    print(record["counts"])
