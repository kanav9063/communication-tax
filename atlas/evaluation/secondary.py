"""Post-launch diagnostics. These operate only on sealed evidence copies."""

import json

from behavior import Trace
from comtax.ledger import digest
from comtax.plan import require
from evaluation import banking, delivery, feedback, repository, sql

RULES = {**banking.RULES, **delivery.RULES, **feedback.RULES, **sql.RULES, **repository.RULES}
RATES = banking.RATES | delivery.RATES | feedback.RATES | sql.RATES | repository.RATES


def catalog():
    """The Site validates each new score against the same registered definition."""
    return {
        name: dict(rule=rule, version="1", rubric_hash=digest(rule), proportion=name in RATES)
        for name, rule in RULES.items()
    }


def describe(log, events):
    require(events[-1]["kind"] == "finish", "Secondary scores require a finished trial")
    row = events[0]["payload"]["meta"]["assignment"]
    values = delivery.describe(events)
    if row["method"] == "solver":
        values.update(feedback.describe(events))
    if row["setting"] == "bank" and row["method"] == "solver":
        values.update(banking.describe(Trace(log, events)))
    if row["setting"] in {"sql", "hil"} and row["method"] == "solver":
        values.update(sql.describe(Trace(log, events)))
    if row["setting"] in {"verified", "dialogue", "opening", "pro"} and row["method"] == "solver":
        values.update(repository.describe(Trace(log, events)))
    return values


def attach(log, aid):
    events = log.trace(aid)
    existing = {(s["metric"], s["version"], s["reviewer"]): s for s in log.scores(aid)}
    results = describe(log, events)
    ids = []
    for key, stats in results.items():
        v = stats["value"]
        require(
            v is None or (0 <= v <= 1 if key in RATES else type(v) is int and v >= 0),
            "Invalid secondary score",
        )
        old = existing.get((key, "1", "deterministic"))
        if old:
            require(
                old["head"] == events[-1]["hash"]
                and old["rubric"] == RULES[key]
                and all(old[k] == x for k, x in stats.items()),
                "Existing secondary score changed",
            )
            ids.append(old["id"])
        else:
            ids.append(
                log.add_score(aid, key, "1", reviewer="deterministic", rubric=RULES[key], **stats)
            )
    return ids


if __name__ == "__main__":
    print(json.dumps(catalog(), sort_keys=True, indent=2))
