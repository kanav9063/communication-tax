"""Read-only timing of visible runner summaries around observed edits.

Applied separately from all original metrics. No commands are evaluated.
A summary is evidence about the text returned by a call. Even a match with a
checkout fingerprint is insufficient to establish which code a process ran.
"""

from behavior.trace import Trace
from comtax.plan import require
from evaluation import repository


def compare(log, events):
    """Return event numbers in an independent, post-launch review record."""
    require(events[-1]["kind"] == "finish", "Expected a closed ledger")
    t = Trace(log, events)
    require(
        t.row["method"] == "solver"
        and t.row["setting"] in {"opening", "verified", "dialogue", "pro"},
        "Expected an independent coding run",
    )
    state = repository.describe(t)["repo.summary_calls"]
    shells = [a for a in t.actions if a.name == "run_shell" and a.actor == "solver"]
    receipts = [i for i, p in t.payloads("artifact") if p.get("label") == "patch"]
    require(len(receipts) == 1, "A single submitted patch is required")
    result = dict(
        head=events[-1]["hash"],
        calls=len(shells),
        patch=receipts[0],
        summaries=None,
        edits=None,
        before=None,
        during=None,
        after=None,
        final_tracked=None,
    )
    if state["value"] is None:
        return dict(result, reason="missing_shell_output")
    hits = state["evidence"]
    result["summaries"] = hits
    diagnostics = t.payloads("diagnostic")
    changes = [(i, p) for i, p in diagnostics if p.get("source") == "checkout_change"]
    finals = [(i, p["files"]) for i, p in diagnostics if p.get("source") == "checkout_final"]
    if len(changes) != len(shells) or len(finals) != 1:
        return dict(result, reason="missing_snapshot")
    at, final = finals[0]
    if not final["available"]:
        return dict(result, reason="missing_final")
    require(at < receipts[0], "Snapshot recorded after patch")
    prior = None
    edits = []
    for action, (i, p) in zip(shells, changes, strict=True):
        require(action.pos < i < action.end < at, "Snapshot outside shell call or after seal")
        a, b = p["before"], p["after"]
        if not a["available"] or not b["available"]:
            return dict(result, reason="missing_snapshot")
        if prior is not None and a != prior:
            return dict(result, reason="discontinuity")
        if a != b:
            edits.append(action)
        prior = b
    if prior is not None and final != prior:
        return dict(result, reason="discontinuity")
    result["edits"] = [a.pos for a in edits]
    if not edits:
        return dict(result, reason="no_observed_change")
    first, last = edits[0], edits[-1]
    before = [a.pos for a in shells if a.pos in hits and a.end < first.pos]
    after = [a.pos for a in shells if a.pos in hits and a.pos > last.end]
    result.update(
        before=before, after=after, during=[h for h in hits if h not in before and h not in after]
    )
    if final["untracked"]:
        return dict(result, reason="untracked_paths")
    if not final["tracked_dirty"]:
        return dict(result, reason="clean_final")
    return dict(result, reason="assessable", final_tracked=after.copy())
