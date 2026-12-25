"""Compare the actual retrieval content and its variable timing suffix separately."""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax.banking import search_text
from comtax.ledger import digest
from comtax.plan import TASKS, require

QUERIES = ("referral", "credit card", "payment", "balance", "refund", "fee", "deposit", "transfer")


def collect(n):
    from tau2.domains.banking_knowledge import environment as banking

    from verify_tau import reset

    kb = banking.get_knowledge_base()
    registry = {t.id: t for t in banking.get_tasks()}
    out = {}
    for i, k in enumerate(TASKS["bank"][: n or None]):
        t = registry[k]
        bank = banking.get_environment(retrieval_variant="bm25_grep", task=t, knowledge_base=kb)
        state = reset(bank, t)
        q = QUERIES[i % len(QUERIES)]
        value = bank.make_tool_call("KB_search", query=q)
        plain, clock = search_text(value)
        search = bank.make_tool_call("grep", pattern=q)
        require(plain and search, "Missing document response")
        require(
            [bank.get_db_hash(), bank.get_user_db_hash()] == state, "Lookup changed the account"
        )
        out[k] = {
            "query": q,
            "hash": digest(value),
            "clock": clock,
            "documents": digest(plain),
            "grep": digest(search),
            "initial": digest(state),
        }
    return out


def compare(a, b):
    require(a.keys() == b.keys() and a, "Different Banking cases")
    counts = Counter(pairs=len(a), queries=len(set(x["query"] for x in a.values())))
    for key, first in a.items():
        second = b[key]
        for field in ("initial", "documents", "grep", "query"):
            counts[field + "_match"] += int(first[field] == second[field])
        counts["byte_match"] += int(first["hash"] == second["hash"])
        counts["different_timing"] += int(first["clock"] != second["clock"])
        counts["timing_only"] += int(
            first["hash"] != second["hash"]
            and first["documents"] == second["documents"]
            and first["clock"] != second["clock"]
        )
    valid = all(
        counts[k + "_match"] == len(a) for k in ("initial", "documents", "grep", "query")
    ) and counts["byte_match"] + counts["timing_only"] == len(a)
    return dict(
        counts=dict(counts),
        stable_content=valid,
        provider_calls=0,
        scope="One fixed search and grep per selected account, repeated in fresh processes. The published tool includes elapsed milliseconds in KB_search. Store and show the full native result. Only the offline content check isolates the trailing timing line.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--all", action="store_true")
    p.add_argument("--compare", nargs=2, type=Path)
    a = p.parse_args()
    r = (
        compare(*(json.loads(k.read_bytes()) for k in a.compare))
        if a.compare
        else collect(0 if a.all else 1)
    )
    with a.out.open("x") as f:
        json.dump(r, f, indent=2, sort_keys=True)
    if a.compare:
        print(r["counts"])
        require(r["stable_content"], "Unexpected Banking differences")
    else:
        print(len(r), "accounts checked")
