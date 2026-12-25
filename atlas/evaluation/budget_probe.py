"""Offline by default. Examine editor generation stops on isolated replays.

Replay an exact failed Neon rewrite at the recorded limit and at twice that
limit. These are new, paired diagnostic calls. No customer receives the replay
and the original assignment remains failed, irrespective of results here.
"""

import argparse
import json
import os
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from comtax.forecast import cost
from comtax.ledger import Ledger, check_clean, digest
from comtax.plan import require
from comtax.provider import connect
from comtax.site import private_write
from comtax.vertex import parse, payload, visible
from ops.incidents import verify_thinking_limit

ENDPOINT = "gemini-4-neon"
CAPS = (4096, 8192)
PAIRS = 4


def original(folder):
    with Ledger(folder / "copy.sqlite", read_only=True) as log:
        [(aid, lane, run, _)] = log.attempts()
        require(folder.name == run and lane == "study", "Wrong source")
        tx = log.trace(aid)
        verify_thinking_limit(tx)
        raw = tx[-3]["payload"]
        require(raw["role"] == "communicator" and not raw["tools"], "Editor request only")
        flow = payload("communicator", ENDPOINT, raw["messages"], [], {})
        require(
            flow == raw["body"]["payload"]
            and flow["generationConfig"]["maxOutputTokens"] == CAPS[0],
            "Saved request could not be reconstructed",
        )
        check_clean(flow)
        return {"source": run, "head": tx[-1]["hash"], "digest": digest(flow)}, flow


def variants(request, limit):
    require(
        limit in CAPS and request["generationConfig"]["maxOutputTokens"] == CAPS[0],
        "Unregistered limit",
    )
    alt = deepcopy(request)
    alt["generationConfig"]["maxOutputTokens"] = limit
    return alt


def queue(origins):
    # Alternate within each pair and between targets. All generations are fresh.
    return [
        dict(source=k, limit=n, pair=rep + 1)
        for rep in range(PAIRS)
        for i, k in enumerate(sorted(origins))
        for n in (CAPS if (i + rep) % 2 == 0 else CAPS[::-1])
    ]


def diagnostic(raw, sequence):
    reply, _ = parse(raw, ENDPOINT, "communicator", sequence)
    return asdict(reply), dict(
        words=len(reply.text.split()),
        delivered_candidate=int(
            reply.stop == "STOP" and bool(reply.text.strip()) and not reply.tools
        ),
        stop=reply.stop,
        thinking=reply.usage["thinking"],
        output=reply.usage["output"],
        usd_known=cost("neon", reply.usage),
    )


def call(log, client, task, body, manifest, index):
    name = "editor.probe." + str(index)
    aid = log.start("pilot", name, dict(plan=digest(manifest), assignment=task))
    log.event(aid, "request", call="q", model=ENDPOINT, role="communicator", body=body)
    raw = None
    try:
        raw = client.post(ENDPOINT, deepcopy(body))
        response, report = diagnostic(raw, index)
        log.event(aid, "response", call="q", role="communicator", model=ENDPOINT, **response)
        log.event(aid, "finish", outcome=None, report=report)
    except Exception as exc:
        record = visible(raw) if raw is not None else getattr(exc, "record", {})
        try:
            check_clean(record)
        except (ValueError, TypeError):
            record = {"retained": False}
        log.event(aid, "failure", code=type(exc).__name__, record=record, retryable=False)
        raise
    return report


def replay(log, manifest, flows):
    rows = []
    for i, (aid, lane, run, _) in enumerate(log.attempts()):
        tx = log.trace(aid)
        task = manifest["cases"][i]
        require(
            lane == "pilot"
            and run == "editor.probe." + str(i + 1)
            and tx[0]["payload"]["meta"] == dict(plan=digest(manifest), assignment=task)
            and [e["kind"] for e in tx[1:]] == ["request", "response", "finish"],
            "Incomplete diagnostic",
        )
        req = variants(flows[task["source"]], task["limit"])
        require(
            tx[1]["payload"] == dict(call="q", model=ENDPOINT, role="communicator", body=req),
            "Input or condition drift",
        )
        parsed, report = diagnostic(tx[2]["payload"]["raw"], i + 1)
        require(
            tx[2]["payload"] == dict(call="q", model=ENDPOINT, role="communicator", **parsed)
            and tx[-1]["payload"] == dict(outcome=None, report=report),
            "Diagnostic result drift",
        )
        rows.append({**task, **report})
    return rows


def run(folder, sources, phase):
    origins = {}
    flows = {}
    for p in sorted(sources):
        ref, req = original(p)
        require(p.name not in origins, "Repeated source")
        origins[p.name] = ref
        flows[p.name] = req
    manifest = dict(
        schema="comtax.editor.diagnostic/1",
        endpoint=ENDPOINT,
        origins=origins,
        cases=queue(origins),
        study=False,
        selected_for_failure=True,
    )
    if phase == "prepare":
        folder.mkdir(mode=0o700, exist_ok=False)
        private_write(folder / "plan.json", manifest)
        print(len(origins), "sources", len(manifest["cases"]), "diagnostic calls planned")
        return
    require(json.loads((folder / "plan.json").read_bytes()) == manifest, "Frozen plan changed")
    with Ledger(folder / "checks.sqlite") as log:
        prior = replay(log, manifest, flows)
        if phase == "report":
            for n in CAPS:
                items = [x for x in prior if x["limit"] == n]
                print(
                    n,
                    len(items),
                    sum(x["delivered_candidate"] for x in items),
                    dict(Counter(x["stop"] for x in items)),
                )
            print("usd", round(sum(x["usd_known"] for x in prior), 6))
            return
        require(
            len(prior) == (0 if phase == "first" else 1),
            "Run a single fresh case and inspect first",
        )
        tasks = manifest["cases"][0:1] if phase == "first" else manifest["cases"][1:]
        conn = connect({ENDPOINT: len(tasks)})
        try:
            for i, row in enumerate(tasks, len(prior) + 1):
                stat = call(
                    log, conn, row, variants(flows[row["source"]], row["limit"]), manifest, i
                )
                print(i, row["source"], row["limit"], stat, flush=True)
        finally:
            conn.close()
        results = replay(log, manifest, flows)
        require(len(results) == len(prior) + len(tasks), "Missing diagnostic")
        log.quick_check()
        log.backup(folder / (phase + ".sqlite"))
    with Ledger(folder / (phase + ".sqlite"), read_only=True) as backup:
        require(replay(backup, manifest, flows) == results, "Restore mismatch")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument(
        "--phase", choices=["prepare", "first", "remaining", "report"], default="prepare"
    )
    parser.add_argument("--authorized-live-diagnostic", action="store_true")
    opts = parser.parse_args()
    require(
        (opts.phase in {"first", "remaining"}) == opts.authorized_live_diagnostic,
        "Explicit live diagnostic flag required",
    )
    run(opts.folder, opts.sources, opts.phase)
