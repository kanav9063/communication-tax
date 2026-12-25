"""Separate a missed opportunity from an unsuccessful attempt to get an answer."""

import re

from behavior.trace import count, score
from comtax.plan import require

RULES = {
    "sql.metadata_denials": "Exploration calls with a SQLite authorization error and a PRAGMA token. Screen for rejected schema requests. Inspect query text before attributing an error to this restriction.",
    "sql.exploration_tables": "Exploration results containing a table, including empty or truncated results. This shows a query ran, not that it was useful.",
    "hil.asked": "At least one question reached the benchmark's clarification interface, independent of how the judge responded.",
    "hil.rejected": "Questions that reached the interface but yielded no matching fact. Excludes the benchmark's cap on repeated matches.",
    "hil.capped": "Questions refused because two prior questions already obtained the same fact.",
    "hil.accepted_share": "Share of delivered questions that returned an uncapped fact. Blank when no question was delivered. Repeat facts can count more than once.",
    "hil.after_rejection": "At least one further question was delivered after a rejected question. Blank if there was no rejection. This can be a different topic.",
    "hil.recovered_fact": "A later question returned a fact after a rejection. Blank if no rejection. The fact can address a different topic.",
}
RATES = {"hil.asked", "hil.accepted_share", "hil.after_rejection", "hil.recovered_fact"}
PRAGMA = re.compile(r"\bpragma(?:_\w+)?\b", re.I)


def describe(t):
    calls = [a for a in t.actions if a.name == "explore_sql" and a.actor == "solver"]
    metadata = [
        a
        for a in calls
        if isinstance(a.result, str)
        and a.result.startswith("Error: not authorized")
        and PRAGMA.search(str(a.args.get("sql", "")))
    ]
    values = {
        "sql.metadata_denials": count(metadata),
        "sql.exploration_tables": count(
            [a for a in calls if isinstance(a.result, dict) and "rows" in a.result]
        ),
    }
    if t.row["setting"] != "hil":
        return values
    questions = [(n, o) for n, o in t.payloads("delivery") if o["kind_name"] == "question"]
    verdicts = [(n, v) for n, v in t.payloads("judge") if v["source"] == "hil"]
    require(len(questions) == len(verdicts), "Question without a verdict")
    last = -1
    for (d, q), (j, v) in zip(questions, verdicts, strict=True):
        require(
            last < d < j
            and q["text"] == v["question"]
            and (not v["capped"] or v["matched"] is None),
            "Unpaired clarification",
        )
        last = j
    unresolved = [n for n, v in verdicts if v["matched"] is None and not v["capped"]]
    capped = [n for n, v in verdicts if v["capped"]]
    matched = [n for n, v in verdicts if v["matched"] is not None and not v["capped"]]
    next_q = [n for n, q in questions if unresolved and n > unresolved[0]]
    next_hit = [n for n in matched if unresolved and n > unresolved[0]]
    values.update(
        {
            "hil.asked": score(int(bool(questions)), [n for n, _ in questions]),
            "hil.rejected": count(unresolved),
            "hil.capped": count(capped),
            "hil.accepted_share": score(
                len(matched) / len(questions) if questions else None,
                [n for n, _ in verdicts],
                met=len(matched),
                total=len(questions),
            ),
            "hil.after_rejection": score(
                int(bool(next_q)) if unresolved else None, unresolved[:1] + next_q[:1]
            ),
            "hil.recovered_fact": score(
                int(bool(next_hit)) if unresolved else None, unresolved[:1] + next_hit[:1]
            ),
        }
    )
    return values
