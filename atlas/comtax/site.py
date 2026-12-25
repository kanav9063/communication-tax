"""Build the public catalog. Separate, allowlisted exports feed the owner-only Site.

The Worker never receives raw API bodies, arguments, artifacts, evaluator reports,
free text notes or reasoning. A site receipt is a projection of a sealed local
attempt. Only signed-off text can leave the machine, with --include-transcript.
"""

import argparse
import gzip
import json
import os
import random
from collections import defaultdict
from pathlib import Path

from .audit import inspect
from .forecast import P, forecast
from .ledger import TERMINAL, Ledger, check_clean, digest, wire
from .plan import (
    ARMS,
    SPLITS,
    STUDY,
    TASKS,
    C,
    by_id,
    cells,
    prompt,
    read,
    require,
    rows,
)
from .review import RUBRICS
from .routing import plan_hash

SCHEMA = "comtax.site/1"


def fixture_examples(db):
    """Only scripted, explicitly identified, synthetic examples may enter a public build."""
    from tempfile import TemporaryDirectory

    from .fixture import demo, row_for

    cases = {}
    with TemporaryDirectory() as root, Ledger(Path(root) / "examples.sqlite") as log:
        for cell in [
            "published.gemma." + a
            for a in ("base", "cap10", "cap10-silent", "cap10-told", "cap10-sham", "shamspell")
        ] + [
            "hil.haiku.plain-silent",
            "verified.gemma.base",
            "verified.gemma.hinglish-silent",
            "dialogue.haiku.hindi-silent",
        ]:
            aid = demo(log, row_for(cell))
            tx = log.trace(aid)
            require(
                tx[0]["payload"]["meta"]["source"] == "synthetic",
                "Refuse external source in a fixture",
            )
            require(
                all(e["payload"]["raw"].get("scripted") for e in tx if e["kind"] == "response"),
                "External response",
            )
            require(inspect(log, aid)["status"] == "complete", "Scripted demonstration failed")
            cases[cell] = public_events(tx, include=True)
    return cases


def check_evidence(checks):
    """Keep the prose and receipt links from silently drifting after a regrade."""
    groups = checks["repeat"]["groups"]
    require(
        len(groups) == 4 and {g["flow"] for g in groups} == {"tau", "car", "sql", "repo"},
        "Need all four fresh adapter receipts",
    )
    for row in groups:
        key = row["flow"] + "-flow"
        require(
            row["ok"] is True and row["identity"] == digest(checks[key]),
            "Refresh the replay receipt for " + key,
        )
    from .customer import SETTINGS, registry

    customers = checks["customers"]
    matrix = checks["matrix"]
    drift = checks["consistency"]
    scheduled = list(cells())
    scope = customers["settings"]
    require(
        customers["frozen"] == digest(read("customers.json"))
        and customers["locked_users"] == len(registry())
        and customers["scenarios"] == sum(len(TASKS[s]) for s in SETTINGS)
        and customers["native_builds"] == 2 * customers["scenarios"]
        and scope == {s: sum(2 * c["n"] for c in scheduled if c["setting"] == s) for s in SETTINGS}
        and customers["planned"] == sum(scope.values())
        and all(checks["selection"]["settings"][s]["different_after"] == 0 for s in SETTINGS),
        "Customer assignment checks no longer match the schedule",
    )
    require(
        matrix["plan"] == plan_hash()
        and matrix["external_calls"] == 0
        and matrix["exact_prompts"] is True
        and matrix["cell_hash"] == digest(sorted(c["cell"] for c in scheduled))
        and matrix["counts"]["cells"] == drift["completed"] == len(scheduled)
        and drift["consistent"] is True
        and not drift["differences"]
        and not drift["missing_versions"]
        and drift["detected"] == sum(drift["challenges"].values())
        and drift["detected"] > 0,
        "Rerun instruction and environment consistency checks",
    )
    grades = checks["grades"]["counts"]
    expected = (
        checks["tau-flow"]["n"]
        + checks["sql-flow"]["runs"]
        + checks["car-flow"]["counts"]["attempts"]
        + checks["repo-flow"]["counts"]["attempts"]
    )
    require(
        grades["total"] == expected
        and grades["conditional"] == checks["repo-flow"]["counts"]["derived"]
        and grades["challenges"] == 3 * (expected - grades["conditional"])
        and checks["grades"]["provider_calls"] == 0
        and checks["grades"]["scripted"] is True,
        "Grade challenges do not cover the recorded paths",
    )


def catalog():
    from behavior import LABELS as behaviors
    from behavior import RATES

    from .activity import LABELS as activities
    from .customer import for_site
    from .release import code_receipt
    from .scoring import LABELS as traits
    from .scoring import version

    checks = {f.stem: read("checks/" + f.name) for f in sorted((C / "checks").glob("*.json"))}
    check_evidence(checks)
    plan = plan_hash()
    require(
        checks["placement"]["plan"] == plan, "Refresh the worker map after changing the catalog"
    )
    # Same generation path as routing, including the neutral role substitution.
    core = {a: prompt(a, "published") for a in ARMS}
    from .optional_style import STYLE, placeholder

    private_style = dict(
        available=not placeholder(core["simple-skill"]),
        length=STYLE["length"],
        marker=STYLE["marker"],
    )
    neutral = {a: prompt(a, "sql") for a in ARMS if prompt(a, "sql") != core[a]}
    estimates = {s: forecast(s) for s in P["scenarios"]}
    models = read("swe-lock.json")
    repos = {r["instance_id"]: r["repo"] for r in rows("coding_tasks.csv")}
    data = dict(
        bootstrap={"seed": 20261225, "state": random.Random(20261225).getstate()[1][:-1]},
        schema=SCHEMA,
        plan=plan,
        study=STUDY,
        splits=SPLITS,
        prompts=core,
        neutral=neutral,
        private_style=private_style,
        cells=list(cells()),
        tasks=TASKS,
        blocks=read("blocks.json"),
        bindings=read("bindings.json"),
        users=for_site(),
        runtime=code_receipt(),
        checks=checks,
        sources=read("source-receipt.json"),
        rubrics=RUBRICS,
        diagnostics={
            k: {
                "rule": v,
                "rubric_hash": digest(v),
                "version": version(k),
                "proportion": k in RATES,
            }
            for k, v in {**traits, **activities, **behaviors}.items()
        },
        planning=P,
        estimates=estimates,
        swe=models,
        repos=repos,
        examples=fixture_examples(None),
    )
    check_clean(data)
    return data


def private_write(path, body):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(wire(body))


def public_events(tx, include=False):
    """Visible strings and counts only. Tool results, IDs, patches and model thoughts stay local."""
    events = []
    for e in tx:
        k, p = e["kind"], e["payload"]
        info = {"seq": e["seq"], "kind": k}
        if k == "driver_opener":
            k = info["kind"] = "opener"
        if (
            k == "user"
            and p["text"] == "###STOP###"
            and tx[0]["payload"]["meta"]["assignment"]["setting"] == "car"
        ):
            continue
        if k in ("user", "delivery", "opener", "draft"):
            t = p["text"]
            info["words"] = len(t.split())
            if include:
                info["text"] = t[:2400]
                info["cut"] = len(t) > 2400
            if k == "delivery":
                info["edited"] = p["edited"]
        elif k in ("tool_call", "tool_result"):
            info.update(actor=p["actor"], tool=p["name"])
            if k == "tool_result" and p["name"] == "ask_human" and p["actor"] == "solver":
                answer = p["result"]
                info["answer_words"] = len(answer.split())
                if include:
                    info["answer"] = answer[:2400]
                    info["answer_cut"] = len(answer) > 2400
        elif k == "response":
            info.update(
                actor=p["role"], ms=round(p["latency_ms"]), tokens=p["usage"].get("output", 0)
            )
        elif k in ("aborted", "failure", "grade", "finish", "artifact"):
            pass
        else:
            continue
        events.append(info)
    if include and len(wire(events)) > 600_000:
        limit_excerpts(events)
    return events


def limit_excerpts(events, budget=600_000):
    """Bound a receipt in UTF-8 bytes, independently of any scores added later.

    Every source turn, word count and truncation flag survives. Give short turns
    their full text and share the rest of the space among longer turns. Binary
    search slices Python code points and measures real serialized JSON bytes.
    """
    targets = [(e, key, e[key]) for e in events for key in ("text", "answer") if key in e]

    def trim(length):
        for e, key, text in targets:
            e[key] = text[:length]

    # Use a conservative bound for flags. Changing false to true saves one byte.
    low, high = 0, max((len(text) for _, _, text in targets), default=0)
    while low < high:
        mid = (low + high + 1) // 2
        trim(mid)
        if len(wire(events)) <= budget:
            low = mid
        else:
            high = mid - 1
    require(low > 0, "Event summary exceeds the preview budget. Export counts only.")
    trim(low)
    for e, key, text in targets:
        if len(text) > low:
            e["cut" if key == "text" else "answer_cut"] = True
    require(len(wire(events)) <= budget, "Preview too large")


def sample(log, aid, include=False):
    tx = log.trace(aid)
    p = tx[0]["payload"]
    require(p["lane"] in ("pilot", "study"), "Wrong scope or stale catalog")
    return _projection(log, aid, tx, include)


def origin(meta, tx):
    """Expose pinned digests only. Uncommitted pilot values stay private."""
    import re

    from .release import sha256

    def checksum(v):
        return v if sha256(v) else None

    sha = meta.get("git_sha")
    worker = meta.get("worker")
    image = meta.get("image_digest")
    # The model identifier is planned. The returned version may be absent or
    # service-specific, so expose its digest rather than inserting free text.
    versions = sorted(
        {
            digest([e["payload"]["role"], e["payload"]["model"], e["payload"]["version"]])
            for e in tx
            if e["kind"] == "response" and e["payload"].get("version")
        }
    )
    return dict(
        runtime=checksum(meta.get("runtime_hash")),
        task=checksum(meta.get("pinned_problem") or meta.get("task_hash")),
        customer=checksum(meta.get("customer_system")),
        worker=worker if type(worker) is int and worker in (2, 3, 4, 5) else None,
        revision=sha if type(sha) is str and re.fullmatch("[0-9a-f]{40}", sha) else None,
        image=checksum(image.removeprefix("sha256:")) if type(image) is str else None,
        versions=digest(versions) if versions else None,
    )


def _projection(log, aid, tx, include):
    p = tx[0]["payload"]
    require(p["meta"]["plan"] == plan_hash(), "Wrong scope or stale catalog")
    require(tx[-1]["kind"] in TERMINAL, "Not a sealed run")
    row = by_id(p["run"])
    require(row == p["meta"]["assignment"], "Changed assignment")
    v = inspect(log, aid)
    # A failed integrity check must never contaminate the task outcome.
    status = v["status"]
    require(status in ("complete", "failure", "aborted", "quarantined"), "Unfinished audit")
    safe = dict(
        run=p["run"],
        attempt=p["attempt"],
        head=tx[-1]["hash"],
        origin=origin(p["meta"], tx) if status != "quarantined" else None,
        status=status,
        outcome=v.get("outcome"),
        flags=v["flags"],
        calls=v.get("calls", {}),
        tools=v.get("tools", 0),
        reasoning=v.get("reasoning", {}),
        usage=v.get("usage", {}),
        ended=tx[-1]["time"],
        count=len(tx),
        events=[],
        scores=[],
    )
    if status != "quarantined":
        safe["events"] = public_events(tx, include)
        safe["scores"] = [
            {k: s[k] for k in ("id", "metric", "version", "value", "rubric_hash", "evidence")}
            for s in log.scores(aid)
        ]
    check_clean(safe)
    require(len(wire(safe)) < 800000, "Summary too large. Use counts without text.")
    return safe


def packets(log, lane, include=False):
    group = defaultdict(list)
    weights = defaultdict(int)

    def wrap(c):
        return dict(schema=SCHEMA, plan=plan_hash(), lane=lane, cell=c, rows=group[c])

    for aid, mode, run, _ in log.attempts():
        if lane != mode:
            continue
        if (
            log.db.execute(
                "SELECT kind FROM events WHERE aid=? ORDER BY seq DESC LIMIT 1", (aid,)
            ).fetchone()[0]
            not in TERMINAL
        ):
            continue
        item = sample(log, aid, include)
        c = by_id(run)["cell"]
        size = len(wire(item))
        if len(group[c]) >= 24 or weights[c] + size > 850000:
            yield wrap(c)
            group[c] = []
            weights[c] = 0
        group[c].append(item)
        weights[c] += size
    for c in group:
        if group[c]:
            yield wrap(c)


def archived(folder):
    """Per-episode numerical drilldowns with a digest matching the aggregate catalog."""
    for code, receipt in read("checks/legacy.json")["arms"].items():
        d = json.load(gzip.open(Path(folder) / (code + ".private.json.gz")))
        records = d["rows"]
        require(
            not d["gaps"] and len(records) == receipt["n"] and digest(records) == receipt["digest"],
            "Archive drift",
        )
        require(
            sum(x[2] for x in records) == receipt["success"]
            and sum(sum(x[4]) for x in records) == receipt["words"],
            "Archive counts",
        )
        obj = dict(schema=SCHEMA, plan=plan_hash(), lane="archive", cell=code, rows=records)
        check_clean(obj)
        yield obj


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["catalog", "archive", "pilot", "study"])
    p.add_argument("out", type=Path)
    p.add_argument("--source", type=Path)
    p.add_argument(
        "--include-transcript",
        action="store_true",
        help="For text cleared for the private site only",
    )
    a = p.parse_args()
    if a.action == "catalog":
        require(not a.source and not a.include_transcript, "No external inputs in a catalog")
        a.out.write_bytes(wire(catalog()) + b"\n")
        return
    require(a.source and a.source.exists(), "Source does not exist")
    a.out.mkdir(parents=True, mode=0o700, exist_ok=False)

    def emit(data):
        for item in data:
            private_write(a.out / (item["cell"] + "." + digest(item) + ".json"), item)

    if a.action == "archive":
        emit(archived(a.source))
    else:
        with Ledger(a.source, read_only=True) as log:
            # One SQLite snapshot even when another process is appending grades.
            log.db.execute("BEGIN")
            emit(packets(log, a.action, a.include_transcript))


if __name__ == "__main__":
    main()
