"""One-way edits after a sealed autonomous run. No independent score."""

from .plan import require
from .routing import Session, plan_hash


def derive(log, row, transport, metadata, *, parent_aid, lane="fixture", attempt=1):
    require(row["method"] == "conditional", "Cannot derive an interactive trajectory")
    parent = log.trace(parent_aid)
    start = parent[0]["payload"]
    finish = parent[-1]
    require(start["run"] == row["parent"] and start["lane"] == lane, "Wrong baseline ID or lane")
    require(
        start["meta"]["plan"] == plan_hash() and finish["kind"] == "finish",
        "Unsealed or stale parent",
    )
    require(start["meta"]["assignment"]["arm"] == "base", "Parent has a communication intervention")
    texts = [e for e in parent if e["kind"] == "delivery"]
    require(
        all(e["payload"]["stage"] == "final" and not e["payload"]["edited"] for e in texts),
        "Unexpected baseline message",
    )
    require(len(texts) <= 1, "Expected at most one final message")
    provenance = dict(metadata, parent_head=finish["hash"], parent_aid=parent_aid)
    with Session(log, row, transport, "", provenance, lane=lane, attempt=attempt) as s:
        if texts:
            e = texts[0]
            s.deliver("from/" + str(e["seq"]), e["payload"]["text"], stage="final", kind="exit")
        s.grade(
            None,
            native="inherited",
            details={"baseline": parent_aid, "source_head": finish["hash"], "applies": bool(texts)},
            reason="edited_only" if texts else "no_final_text",
        )
        return s.aid
