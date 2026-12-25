"""Independently recalculate delivery metrics on counts-only, sealed study packets.

Run on a destination machine with verified replicas. This code can only read from
the custody folders. It emits counts and scores without text. A scored trial may have no assessable messages.
"""

import json
import math
from collections import Counter
from hashlib import sha256
from pathlib import Path

from comtax.placement import worker_for
from comtax.plan import by_id, require
from comtax.site import SCHEMA, plan_hash
from ops import postclose
from ops.intake import active


def _value(vals):
    return sum(vals) / len(vals) if vals else None


def counts(events, native, original):
    """Match consecutive draft and dispatch events using the immutable order.

    The full-ledger export already verifies the draft hash, turn stage and event ID.
    Check turn order again here without having to publish the delivery contents.
    """
    seq = [e["seq"] for e in events]
    require(seq == sorted(set(seq)), "Out-of-order events")
    draft = None
    turns = []
    for e in events:
        if e["kind"] == "draft":
            require(draft is None, "Overlapping drafts")
            draft = e["words"]
            require(type(draft) is int and draft > 0, "Empty draft")
        elif e["kind"] == "delivery":
            n = e["words"]
            require(
                draft is not None and type(n) is int and n > 0, "Missing draft or blank message"
            )
            require(
                type(e["edited"]) is bool and (e["edited"] or n == draft),
                "Word count changed without an edit",
            )
            turns.append((draft, n, e["edited"]))
            draft = None
    require(draft is None, "Undelivered draft on a completed attempt")
    calls = [e["tool"] for e in events if e["kind"] == "tool_call" and e["actor"] == "solver"]
    tools = sum(name not in {"ask_human", "finish_work", "submit_sql"} for name in calls)
    ns = [n for _, n, _ in turns]
    n = len(ns)
    compliant = sum(x <= 10 for x in ns)
    cap = int(compliant == n) if n else None
    edited = [(d, k) for d, k, used in turns if used]
    eligible = [k for d, k in edited if d > 10]
    return {
        "ten.all": cap,
        "ten.joint": cap * native if original and n else None,
        "ten.message": compliant / n if n else None,
        "work.solver_tools": tools if original else None,
        "work.user_questions": calls.count("ask_human") if original else None,
        "reply.available": int(n > 0),
        "reply.max_words": max(ns, default=None),
        "reply.first_words": ns[0] if n else None,
        "reply.ten_over": sum(max(x - 10, 0) for x in ns) if n else None,
        "reply.before_words": sum(d for d, _, _ in turns) if n else None,
        "reply.shortened": _value([k < d for d, k in edited]),
        "reply.repaired_cap": _value([k <= 10 for k in eligible]),
    }, dict(
        delivered=n,
        words=sum(ns),
        within=compliant,
        edited=len(edited),
        overlong_drafts=len(eligible),
        repaired_drafts=sum(k <= 10 for k in eligible),
    )


def record(row, run):
    """Preserve a failed attempt without turning an incomplete prefix into a grade."""
    require(row["status"] in ("complete", "failure", "aborted"), "Unresolved or live")
    require(type(row["attempt"]) is int and row["attempt"] == 1, "Unexpected retries")
    original = run["method"] == "solver"
    value = row["outcome"]
    require(
        (type(value) in (int, float) and 0 <= value <= 1)
        if (original and row["status"] == "complete")
        else value is None,
        "Missing or unexpected outcome",
    )
    core = dict(status=row["status"], score=value, head=row["head"], active=active(run))
    if row["status"] != "complete":
        return core
    checks, extra = counts(row["events"], value, original)
    scores = row["scores"]
    fields = {v["metric"]: v["value"] for v in scores}
    require(len(fields) == len(scores), "Ambiguous score versions")
    for key, expected in checks.items():
        require(key in fields and fields[key] == expected, f"{run['run']} packet mismatch {key}")
    require(
        all(
            v is None or (isinstance(v, (float, int)) and math.isfinite(v)) for v in fields.values()
        ),
        "Non-numeric score",
    )
    return dict(core, **extra, metrics=fields)


def review(vault, source):
    """Compare every packet row with the independently verified host receipt."""
    paths = {}
    for p in Path(vault).glob("vm*/*/evidence/runs/*/receipt.json"):
        require(p.parent.name not in paths, "Repeated backup name")
        paths[p.parent.name] = p.parent
    rows = {}
    totals = Counter()
    for path in sorted(source):
        data = path.read_bytes()
        packet = json.loads(data)
        require(
            packet["schema"] == SCHEMA
            and packet["lane"] == "study"
            and packet["plan"] == plan_hash(),
            "Mixed study",
        )
        require(
            path.name == packet["cell"] + "." + sha256(data).hexdigest() + ".json",
            "Bad packet digest",
        )
        for item in packet["rows"]:
            k = item["run"]
            run = by_id(k)
            require(k not in rows and run["cell"] == packet["cell"], "Duplicate or misfiled")
            job = paths[k]
            worker = worker_for(run)
            require(
                item["origin"]["worker"] == worker and job.parents[3].name == f"vm{worker}",
                k + " wrong worker",
            )
            receipt = postclose.read_receipt(job)
            r = receipt["audit"]
            require(
                r["run"] == k
                and r["status"] == item["status"]
                and r["head"] == item["head"]
                and r.get("outcome") == item["outcome"],
                k + " wrong receipt",
            )
            totals["all"] += 1
            restored = bool(receipt.get("postclose"))
            totals["postclose"] += int(restored)
            rows[k] = dict(record(item, run), restored=restored, worker=worker)
            totals["active" if active(run) else "retired"] += 1
            totals[item["status"]] += 1
    require(rows, "No packet records")
    return dict(rows=rows, counts=totals, plan=plan_hash())
