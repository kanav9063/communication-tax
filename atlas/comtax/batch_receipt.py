"""Numeric review summaries tied to exact attempt heads and grade IDs.

No reviewer notes, free text, case IDs or model content appear in the packet.
The owner authenticates to the private service. This is a consistency check,
not a signature or permission to start work.
"""

from collections import defaultdict

from .ledger import digest
from .plan import cells, require
from .release import code_receipt
from .routing import plan_hash

SCHEMA = "comtax.review/1"


def group_keys():
    return {("all", "all")} | {(c["model"], c["wave"]) for c in cells()}


def group_cells(model, wave):
    require((model, wave) in group_keys(), "Unknown batch")
    return sorted(
        c["cell"] for c in cells() if model == "all" or c["model"] == model and c["wave"] == wave
    )


def batch_hash(lane, model, wave, heads):
    """Fold sorted attempt and score IDs per cell, then sort cells. All identifiers are ASCII."""
    members = group_cells(model, wave)
    grouped = defaultdict(list)
    for aid, head, scores in heads:
        mode, run, attempt = aid.split(":")
        require(mode == lane and head, "Unmirrored attempt")
        cell = run.rsplit(".", 2)[0]
        grouped[cell].append([run, int(attempt), head, sorted(scores)])
    require(set(grouped) <= set(members), "Batch has unknown cells")
    return digest([[c, digest(sorted(grouped[c])) if c in grouped else None] for c in members])


def build(frozen, lane, report, heads):
    """Only whole model-wave reviews and the joint review are published. Preserve local subgroups."""
    model, wave = frozen["model"], frozen["wave"] or "all"
    if (
        (model, wave) not in group_keys()
        or frozen["setting"]
        or frozen["repeat"]
        or not heads
        or report["attempts"].get("open")
        or report["quarantined"]
    ):
        return None
    require(
        frozen["plan"] == plan_hash() and report["lane"] == lane and not report["unplanned"],
        "Unexpected review scope",
    )
    require(len(frozen["runs"]) == report["expected"], "Incomplete assignment")
    return dict(
        schema=SCHEMA,
        plan=plan_hash(),
        runtime=code_receipt(),
        lane=lane,
        model=model,
        wave=wave,
        root=batch_hash(lane, model, wave, heads),
        report=digest(report),
        expected=report["expected"],
        attempts=len(heads),
        completed=report["status"].get("complete", 0),
        missing=report["status"].get("missing", 0),
        required=len(report["queue"]),
        pending=len(report["pending"]),
        rejected=len(report["rejected"]),
        differences=len(report["consistency"]["differences"]),
        finished=report["review_complete"],
    )
