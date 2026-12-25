"""Join private receipts into a non-identifying aggregate with paired uncertainty."""

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

from comtax.analysis import by_lengths, paired
from comtax.ledger import digest
from comtax.plan import TASKS, require

NAMES = [
    "No rule",
    "Direct · Cap 10",
    "Silent · Cap 10",
    "Told · Cap 10",
    "Direct · Caveman",
    "Silent · Caveman",
    "Told · Caveman",
    "Direct · Minimize words",
    "Silent · Minimize words",
    "Told · Minimize words",
    "Sham Told · Cap 10",
    "Sham spelling",
    "Memory · Cap 10",
    "Revised · No rule",
    "Revised · Silent",
    "Revised · Told",
]
TEN = {2, 3, 4, 13, 15, 16}


def rollup(folder):
    arms = {}
    totals = Counter()
    samples = {}
    universe = {(k, r) for k in TASKS["published"] for r in range(4)}
    for i, name in enumerate(NAMES, 1):
        arm = f"s{i:02d}"
        view = json.loads(gzip.decompress((folder / f"{arm}.private.json.gz").read_bytes()))
        r = json.loads((folder / f"{arm}.json").read_text())
        t = r["totals"]
        require(
            not view["gaps"]
            and t["n"] == t["replayed"] == t["sent_match"] == t["drafts_match"] == 616,
            "Archive gaps",
        )
        require(digest(view["rows"]) == r["rows_digest"] and r["condition"] == arm, "Stale receipt")
        data = {(row[0], row[1]): row for row in view["rows"]}
        require(set(data) == universe, "Missing task or trial")
        require(
            sum(by_lengths(z[4])["every"] * z[2] for z in data.values()) == t["both"],
            "Joint score mismatch",
        )
        lengths = sorted(n for z in data.values() for n in z[4])
        require(sum(lengths) == t["words"] and len(lengths) == t["messages"], "Length mismatch")
        totals.update(t)
        arms[arm] = {
            "label": name,
            "cap": i in TEN,
            "n": t["n"],
            "success": t["success"],
            "messages": t["messages"],
            "words": t["words"],
            "draft_words": t["draft_words"],
            "handed_off": t["handed_off"],
            "p50": lengths[len(lengths) // 2],
            "p95": lengths[int(0.95 * len(lengths))],
            "edited_greetings": t["changed_openers"],
            "payloads": t["assistant_payloads"],
            "reasoning_available": t["with_reasoning"],
            "digest": r["rows_digest"],
        }
        if i in TEN:
            arms[arm].update(within=t["within"], over_ten=t["over_ten"], both=t["both"])
        samples[arm] = {
            m: {k: f(row) for k, row in data.items()}
            for m, f in [
                ("task", lambda row: row[2]),
                ("both", lambda row: row[2] * by_lengths(row[4])["every"]),
            ]
        }
    contrasts = []
    for ai, bi in [
        (1, 2),
        (1, 3),
        (2, 3),
        (3, 4),
        (1, 11),
        (11, 4),
        (1, 12),
        (1, 5),
        (1, 8),
        (14, 15),
        (15, 16),
    ]:
        a, b = f"s{ai:02d}", f"s{bi:02d}"
        for metric in ["task", "both"] if {ai, bi} <= TEN else ["task"]:
            stats = paired(samples[a][metric], samples[b][metric], expected=universe)
            contrasts.append(dict(a=a, b=b, metric=metric, **stats))
    return dict(
        n=totals["n"],
        messages=totals["messages"],
        views=totals["raw_views"],
        mixed=totals["mixed_payloads"],
        payloads=totals["assistant_payloads"],
        reasoning=totals["with_reasoning"],
        regraded=totals["replayed"],
        word_matches=totals["sent_match"],
        arms=arms,
        contrasts=contrasts,
    )


if __name__ == "__main__":
    result = rollup(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(
        json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    print(result["n"], result["messages"])
    print(
        [
            (r["a"], r["b"], r["delta"], r["lo"], r["hi"])
            for r in result["contrasts"]
            if r["metric"] == "both"
        ]
    )
