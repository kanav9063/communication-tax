"""Versioned, post-hoc scores. Automatic diagnostics never certify style or translation quality."""

import re
from collections import Counter

from .ledger import digest
from .letters import REF, label
from .plan import require

LABELS = {
    "guideline.message": "Share of delivered turns at or below 25 intermediate or 100 final words. The guideline permits exceptions. This records the numeric threshold only.",
    "guideline.episode": "All delivered turns at or below their pre-dispatch 25 or 100 word threshold. Missing when there is no delivered message.",
    "script.devanagari": "Share of alphabetic characters in the Devanagari script. An orthographic diagnostic, never a language or quality rating.",
    "script.latin": "Share of alphabetic characters with Latin Unicode names. This cannot separate English, Romanized Hindi and Hinglish.",
    "style.list_marker": "Fraction of messages with a line beginning with a bullet or numbered-list marker. Manual checks are needed for actual list or explanation restrictions.",
    "work.solver_tools": "Private solver tool invocations, excluding the analyst question and finish/submit controls. Compare only within the same tool surface.",
    "work.user_questions": "Questions in ask_human tool arguments. Other dialogue is not counted as explicit analyst questions.",
}


def version(metric):
    return "2" if metric in ("script.latin", "script.devanagari") else "1"


def describe(tx):
    require(tx[-1]["kind"] == "finish", "Score complete attempts only")
    deliveries = [e for e in tx if e["kind"] == "delivery"]
    msg_cites = [e["seq"] for e in deliveries]
    stats = Counter()
    letters = Counter()
    lengths = []
    for event in deliveries:
        p = event["payload"]
        stage = p["stage"]
        require(stage in ("intermediate", "final"), "Unspecified reply stage")
        msg = p["text"]
        words = len(msg.split())
        require(words > 0, "Empty delivered text")
        ceiling = 100 if stage == "final" else 25
        stats[stage] += 1
        stats["within"] += int(words <= ceiling)
        stats["markers"] += int(bool(re.search(r"(?m)^\s*(?:[-*+•]|\d+[.)])\s+\S", msg)))
        lengths.append([event["seq"], stage, words, ceiling])
        for ch in msg:
            script = label(ch)
            if script:
                letters[script] += 1
    n, nc = len(deliveries), sum(letters.values())
    results = {}

    def add(k, val, cites, d):
        results[k] = dict(value=val, evidence=cites, details=d)

    for key in ["devanagari", "latin"]:
        add(
            "script." + key,
            letters[key] / nc if nc else None,
            msg_cites,
            dict(
                letters=nc,
                scripts=dict(letters),
                unicode_version=REF["unicode"],
                lookup_sha256=REF["lookup_sha256"],
            ),
        )
    add("guideline.message", stats["within"] / n if n else None, msg_cites, dict(words=lengths))
    add(
        "guideline.episode",
        int(stats["within"] == n) if n else None,
        msg_cites,
        dict(words=lengths),
    )
    add(
        "style.list_marker",
        stats["markers"] / n if n else None,
        msg_cites,
        dict(marked=stats["markers"], n=n),
    )
    calls = [e for e in tx if e["kind"] == "tool_call" and e["payload"]["actor"] == "solver"]
    private = [
        e for e in calls if e["payload"]["name"] not in ("finish_work", "submit_sql", "ask_human")
    ]
    questions = [e for e in calls if e["payload"]["name"] == "ask_human"]
    main = tx[0]["payload"]["meta"]["assignment"]["method"] == "solver"
    for key, items in [("work.solver_tools", private), ("work.user_questions", questions)]:
        add(
            key,
            len(items) if main else None,
            [e["seq"] for e in items],
            dict(fresh_solve=main, by_name=dict(Counter(e["payload"]["name"] for e in items))),
        )
    return results


def attach(log, aid):
    tx = log.trace(aid)
    before = {(v["metric"], v["reviewer"], v["version"]): v for v in log.scores(aid)}
    ids = []
    for metric, stats in describe(tx).items():
        key = metric, "deterministic", version(metric)
        if key in before:
            stored = before[key]
            require(
                stored["head"] == tx[-1]["hash"]
                and stored["rubric"] == LABELS[metric]
                and all(stored[k] == value for k, value in stats.items()),
                "Score drift. Use a new version",
            )
            ids.append(stored["id"])
        else:
            ids.append(
                log.add_score(
                    aid,
                    metric,
                    version(metric),
                    reviewer="deterministic",
                    rubric=LABELS[metric],
                    **stats,
                )
            )
    return ids


def external(log, aid, data):
    """Versioned private annotation with citeable evidence. Never substitutes for integrity review."""
    required = {
        "head",
        "metric",
        "version",
        "reviewer",
        "value",
        "rubric",
        "notes",
        "evidence",
        "scale",
    }
    require(type(data) is dict and set(data) == required, "Unrecognized annotation keys")
    events = log.trace(aid)
    require(
        data["head"] == events[-1]["hash"] and events[-1]["kind"] == "finish",
        "Stale or incomplete attempt",
    )
    require(
        re.fullmatch(r"extra\.[A-Za-z0-9_.-]{1,72}", data["metric"])
        and ".." not in data["metric"]
        and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", data["version"]),
        "Use an extra.* metric and a stable version",
    )
    scale = data["scale"]
    require(
        isinstance(scale, list)
        and len(scale) == 2
        and all(type(x) in (int, float) for x in scale)
        and scale[0] < scale[1],
        "Supply an increasing pair of numeric scale endpoints",
    )
    v = data["value"]
    require(
        v is None or type(v) in (int, float) and scale[0] <= v <= scale[1], "Outside declared range"
    )
    require(
        isinstance(data["notes"], str)
        and data["notes"].strip()
        and isinstance(data["evidence"], list)
        and data["evidence"],
        "Cite an event and explain the decision",
    )
    details = dict(scale=scale, definition=digest([data["rubric"], scale]))
    return log.add_score(
        aid, **{k: v for k, v in data.items() if k not in ("head", "scale")}, details=details
    )
