"""Action history for the CAR and SQL tasks. Do not infer intent from a message."""

from comtax.plan import require

from .trace import count, score

LABELS = {
    "car.changes": "Tool invocations changing the recorded car context. A change can be appropriate or inappropriate.",
    "car.reversions": "Changes returning the entire recorded context to one seen before this action. Partial reversals do not count.",
    "car.reply_before_change": "At least one delivered reply before the first car context change. Null without a change. Read the exchange to distinguish clarification from a statement.",
    "car.execution_errors": "Number of tool execution errors added during the observed trajectory. Excludes failures in reference replay.",
    "sql.first_query_after_fact": "At least one matched, uncapped clarification before the first exploratory SQL query. Null without a query.",
    "sql.fact_coverage": "Distinct matched, uncapped clarification IDs divided by listed blocker IDs. Null when the reference is absent.",
    "sql.success_after_error": "At least one later exploration returned a table after the first exploration error. Null without an earlier error. A table can be wrong.",
    "sql.checked_submission": "The submitted SQL text produced an untruncated exploratory result before submission. Strips outer whitespace only. Null without a submission.",
    "sql.truncated": "Exploration calls whose results were truncated on delivery to the solver.",
    "sql.repeated_queries": "Explorations repeating an earlier query after trimming outer whitespace. Counts second and later occurrences.",
}


def car(t):
    if not t.has_states():
        return {k: score(None, []) for k in LABELS if k.startswith("car.")}
    changes = []
    undo = []
    seen = set()
    for a in t.actions:
        previous = a.state["before"]["car"]
        after = a.state["after"]["car"]
        seen.add(previous)
        if after != previous:
            changes.append(a)
            if after in seen:
                undo.append(a)
        seen.add(after)
    first = changes[0] if changes else None
    prior = [i for i in t.delivered if first and i < first.pos]
    checks = [(i, p) for i, p in t.payloads("diagnostic") if p["source"] == "car_tool"]
    require(len(checks) == len(t.actions), "Incomplete CAR diagnostics")
    return {
        "car.changes": count(changes),
        "car.reversions": count(undo),
        "car.reply_before_change": score(int(bool(prior)) if first else None, prior + changes[:1]),
        "car.execution_errors": score(
            sum(p["errors"] for _, p in checks), [i for i, p in checks if p["errors"]]
        ),
    }


def sql(t):
    trials = [a for a in t.actions if a.name == "explore_sql"]
    valid = [a for a in trials if isinstance(a.result, dict) and "rows" in a.result]
    errors = [a for a in trials if isinstance(a.result, str) and a.result.startswith("Error:")]
    submissions = [
        a
        for a in t.actions
        if a.name == "submit_sql"
        and isinstance(a.result, str)
        and a.result.startswith("Submission recorded.")
    ]
    require(len(submissions) <= 1, "Multiple submissions")
    recovered = [a for a in valid if errors and a.pos > errors[0].end]
    repeats = []
    checked = []
    seen = set()
    for a in trials:
        query = a.args.get("sql")
        if not isinstance(query, str) or not query.strip():
            continue
        query = query.strip()
        if query in seen:
            repeats.append(a)
        seen.add(query)
        if (
            submissions
            and a.end < submissions[0].pos
            and query == submissions[0].args["sql"].strip()
            and a in valid
            and not a.result["truncated"]
        ):
            checked.append(a)
    result = {
        "sql.success_after_error": score(
            int(bool(recovered)) if errors else None, errors[:1] + recovered[:1]
        ),
        "sql.checked_submission": score(
            int(bool(checked)) if submissions else None, checked + submissions
        ),
        "sql.truncated": count([a for a in valid if a.result["truncated"]]),
        "sql.repeated_queries": count(repeats),
    }
    if t.row["setting"] == "hil":
        blockers = {x["id"] for x in (t.reference or {}).get("judge_only", [])}
        facts = [
            (pos, p["matched"])
            for pos, p in t.payloads("judge")
            if p["source"] == "hil" and p["matched"] is not None and not p["capped"]
        ]
        keys = {k for _, k in facts}
        require(not blockers or keys <= blockers, "Judgment is outside registered blockers")
        primary = [n for n, k in facts if trials and n < trials[0].pos]
        result["sql.first_query_after_fact"] = score(
            int(bool(primary)) if trials else None, primary + trials[:1]
        )
        result["sql.fact_coverage"] = score(
            len(keys) / len(blockers) if blockers else None,
            [p for p, _ in facts],
            listed=len(blockers),
        )
    return result
