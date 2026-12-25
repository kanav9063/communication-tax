"""Benchmark-specific behavior grades computed on a sealed local trace.

These grades cannot enter actor histories or overwrite an earlier evaluation.
"""

from comtax.audit import inspect
from comtax.plan import SETTINGS, require

from . import coding, interaction, tau
from .trace import Trace

LABELS = {**tau.LABELS, **interaction.LABELS, **coding.LABELS}
RATES = {
    "tau.reference_coverage",
    "phone.status_before_change",
    "phone.retested",
    "phone.solver_transfer_outside_reference",
    "bank.document_coverage",
    "bank.before_change",
    "bank.first_change",
    "car.reply_before_change",
    "sql.first_query_after_fact",
    "sql.fact_coverage",
    "sql.success_after_error",
    "sql.checked_submission",
    "repo.tested_final",
    "repo.reran_failed_command",
    "repo.dialogue_before_edit",
}


def describe(log, events, *, strict):
    require(events[-1]["kind"] == "finish", "Unfinished task")
    if events[0]["payload"]["meta"]["assignment"]["method"] != "solver":
        return {}
    t = Trace(log, events)
    s = t.row["setting"]
    if strict:
        t.verify_states()
        if not SETTINGS[s]["coding"]:
            require(t.reference is not None, "Task reference missing")
    if s in ("published", "revised", "bank"):
        values = tau.describe(t)
    elif s == "car":
        values = interaction.car(t)
    elif s in ("sql", "hil"):
        values = interaction.sql(t)
    else:
        require(SETTINGS[s]["coding"], "No analysis for this setting")
        values = coding.describe(t)
    for k, d in values.items():
        v = d["value"]
        require(
            k in LABELS
            and (v is None or (0 <= v <= 1 if k in RATES else type(v) is int and v >= 0)),
            "Invalid behavior value",
        )
    return values


def attach(log, aid):
    """Use a separate reviewer namespace and verify the readback on each repeat."""
    require(inspect(log, aid)["status"] == "complete", "Cannot measure an invalid attempt")
    events = log.trace(aid)
    existing = {(s["metric"], s["version"], s["reviewer"]): s for s in log.scores(aid)}
    added = []
    values = describe(log, events, strict=events[0]["payload"]["lane"] == "study")
    for k, result in values.items():
        before = existing.get((k, "1", "deterministic"))
        if before:
            require(
                before["head"] == events[-1]["hash"]
                and before["rubric"] == LABELS[k]
                and all(before[x] == v for x, v in result.items()),
                "Grade changed. Register a new version.",
            )
            added.append(before["id"])
        else:
            added.append(
                log.add_score(aid, k, "1", reviewer="deterministic", rubric=LABELS[k], **result)
            )
    return added
