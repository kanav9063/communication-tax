"""Independent inventory, recovery and cost checks on private journals."""

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from .audit import inspect
from .forecast import RATES, cost
from .ledger import TERMINAL, Ledger, digest
from .plan import require
from .vertex import NAMES


def usage_receipt(tx):
    """Estimate each response separately, including calls on failed attempts.
    A request without a response is unknown spend, never implicitly priced as zero.
    """
    pending = {}
    counted = set()
    lines = []
    for e in tx:
        k, p = e["kind"], e["payload"]
        if k == "request":
            require(p["call"] not in pending and p["call"] not in counted, "Repeated usage entry")
            pending[p["call"]] = p
        elif k == "response":
            req = pending.pop(p["call"])
            require((p["model"], p["role"]) == (req["model"], req["role"]), "Bad usage link")
            counted.add(p["call"])
            actor = NAMES[p["model"]]
            raw = p["usage"]
            try:
                price = cost(actor, raw)
            except (KeyError, TypeError, ValueError):
                price = None
            lines.append(
                dict(
                    seq=e["seq"],
                    kind="response",
                    model=actor,
                    role=p["role"],
                    usd=price,
                    usage=raw,
                    ms=p["latency_ms"],
                )
            )
    for req in pending.values():
        lines.append(
            dict(kind="unconfirmed", model=NAMES[req["model"]], role=req["role"], usd=None)
        )
    return lines


def finance(log, scope=None):
    """Per-role usage for all attempts including incident retries in the selected lane."""
    metrics = defaultdict(Counter)
    totals = Counter()
    for aid, lane, run, n in log.attempts():
        if scope is not None and lane != scope:
            continue
        lines = usage_receipt(log.trace(aid))
        for line in lines:
            rows = metrics[lane + "/" + line["role"] + "/" + line["model"]]
            for dest in (rows, totals):
                dest["requests"] += 1
                dest["retry_calls"] += int(n > 1)
                if line["usd"] is None:
                    dest["unknown_cost"] += 1
                else:
                    dest["usd_known"] += line["usd"]
                if line["kind"] == "unconfirmed":
                    dest["missing_response"] += 1
                    continue
                dest["ms"] += line["ms"]
                for k, v in line["usage"].items():
                    if type(v) is int:
                        dest[k] += v
    return {
        "total": dict(totals),
        "roles": dict(metrics),
        "price_table": digest(RATES),
        "basis": "Modeled online price per logged response. Fixtures have no bill. Unknown requests can incur charges.",
    }


def inventory(log, *, validate=True):
    """Hash the complete logical contents, independent of file pages, WAL checkpoints and row order."""
    log.quick_check()
    heads = []
    blobs = set()
    stats = Counter()
    incidents = []
    for aid, lane, run, n in sorted(log.attempts()):
        tx = log.trace(aid)
        scores = log.scores(aid)
        require(all(v["head"] == tx[-1]["hash"] for v in scores), "Changed score anchor")
        if n > 1:
            prev = log.trace(f"{lane}:{run}:{n - 1}")
            require(prev[-1]["kind"] in ("failure", "aborted"), "Success overwritten")
        for e in tx:
            if e["kind"] != "artifact":
                continue
            p = e["payload"]
            data = log.fetch(p["sha256"])
            require(len(data.encode()) == p["bytes"], "Artifact length mismatch")
            blobs.add(p["sha256"])
        if validate:
            summary = inspect(log, aid)
            if summary["status"] in ("quarantined", "open"):
                incidents.append((aid, summary["status"]))
        end = tx[-1]
        stats["attempts"] += 1
        stats["events"] += len(tx)
        stats["scores"] += len(scores)
        stats["sealed"] += int(end["kind"] in TERMINAL)
        heads.append((aid, end["hash"], sorted(v["id"] for v in scores)))
    stored = set(x for (x,) in log.db.execute("SELECT hash FROM artifacts"))
    require(blobs == stored, "Unattached or missing artifacts")
    stats["unique_artifacts"] = len(blobs)
    return {
        "counts": dict(stats),
        "digest": digest([heads, sorted(blobs)]),
        "unresolved": incidents,
    }


def snapshot(log, folder):
    from .site import private_write

    out = Path(folder)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    name = out / "evidence.sqlite"
    # Use the SQLite backup protocol. A bare file copy can lose recent WAL transactions.
    log.backup(name)
    with Ledger(name, read_only=True) as restored:
        inventory_record = inventory(restored)
        totals = finance(restored)
    with name.open("rb") as f:
        h = hashlib.file_digest(f, "sha256").hexdigest()
    receipt = dict(
        schema="comtax.snapshot/1", snapshot=h, inventory=inventory_record, charges=totals
    )
    private_write(out / "receipt.json", receipt)
    return receipt


def verify_copy(folder):
    root = Path(folder)
    name = root / "evidence.sqlite"
    ref = json.loads((root / "receipt.json").read_bytes())
    require(ref["schema"] == "comtax.snapshot/1", "Wrong snapshot schema")
    with name.open("rb") as f:
        require(
            hashlib.file_digest(f, "sha256").hexdigest() == ref["snapshot"], "Snapshot bytes differ"
        )
    with Ledger(name, read_only=True) as log:
        require(inventory(log) == ref["inventory"], "Snapshot content differs")
        require(finance(log) == ref["charges"], "Snapshot price or usage changed")
    return ref["inventory"]
