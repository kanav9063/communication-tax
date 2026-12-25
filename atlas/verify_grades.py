"""Verify old scripted attempts, then challenge individual grade records in memory.

A swapped grade can agree with the final outcome bit. These checks deliberately
use copies after replay, independently of the outer hash chain.
"""

import argparse
from collections import Counter
from pathlib import Path

from comtax.audit import inspect
from comtax.grade_audit import check_report
from comtax.ledger import Ledger, digest, wire
from comtax.plan import require


def challenge(log, tx):
    grade = tx[-2]["payload"]
    details = grade["details"]
    terminal = tx[-1]["payload"]
    family = tx[0]["payload"]["meta"]["adapter"]

    def refuse():
        try:
            check_report(log, tx)
        except ValueError:
            return
        raise AssertionError("Incorrect assignment, grade or evidence accepted")

    before = grade["score"]
    grade["score"] = terminal["outcome"] = 1 - int(before)
    refuse()
    grade["score"] = terminal["outcome"] = before
    old = tx[0]["payload"]["meta"]["loaded"]
    tx[0]["payload"]["meta"]["loaded"] = "0" * 64
    refuse()
    tx[0]["payload"]["meta"]["loaded"] = old
    key, target, alter = {
        "tau/1": ("termination_reason", terminal, "changed"),
        "car/1": ("evaluated_trajectory", details, "0" * 64),
        "repo/1": ("report", details, "0" * 64),
        "sql/1": ("submission", details, "0" * 64),
    }[family]
    if family == "tau/1":
        key = "reason"
    original = target[key]
    target[key] = alter
    refuse()
    target[key] = original
    check_report(log, tx)


def run(journals):
    counts = Counter()
    cases = []
    for path in journals:
        with Ledger(path, read_only=True) as log:
            for aid, lane, run, n in log.attempts():
                require(lane == "fixture", "Only offline adapter cases are eligible")
                audit = inspect(log, aid)
                require(audit["status"] == "complete", "Cannot change an invalid original")
                tx = log.trace(aid)
                row = tx[0]["payload"]["meta"]["assignment"]
                counts["total"] += 1
                if row["method"] == "conditional":
                    require(audit["outcome"] is None, "Derived edit received its own grade")
                    counts["conditional"] += 1
                    continue
                counts[row["setting"]] += 1
                cases.append((run, audit["outcome"]))
                before = digest(tx)
                challenge(log, tx)
                require(before == digest(tx), "Unexpected mutation of in-memory fixture")
                counts["challenges"] += 3
    return dict(
        counts=dict(counts),
        cohort=digest(sorted(cases)),
        scripted=True,
        provider_calls=0,
        description="Per original solver episode, reject an inverted result, an alternate input fingerprint and a different stop or evidence link. Journals are opened read only.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("journals", type=Path, nargs="+")
    a = p.parse_args()
    result = run(a.journals)
    with a.out.open("x") as f:
        f.write(wire(result).decode() + "\n")
    print(result)
