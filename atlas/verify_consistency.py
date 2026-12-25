"""Validate comparable conditions and demonstrate that clean individual events are insufficient."""

import argparse
import copy
import json
from collections import Counter
from pathlib import Path

from comtax.audit import inspect
from comtax.drift import BatchChecks
from comtax.ledger import Ledger
from comtax.plan import require


def verify(files, one=False):
    monitor = BatchChecks()
    checks = Counter()
    for file in files:
        with Ledger(file, read_only=True) as log:
            for aid, lane, _, _ in log.attempts():
                require(lane == "fixture", "Never challenge study evidence in place")
                result = inspect(log, aid, monitor=monitor)
                require(result["status"] == "complete", "Incomplete sample")
                tx = log.trace(aid)
                if tx[0]["payload"]["meta"]["assignment"]["method"] != "solver":
                    continue

                def attempt(field, change):
                    v = BatchChecks()
                    v.observe(aid, tx)
                    altered = copy.deepcopy(tx)
                    change(altered)
                    v.observe("alternate", altered)
                    report = v.report()
                    require(
                        any(r["field"] == field for r in report["differences"]),
                        "Drift missed in " + field,
                    )
                    checks[field] += 1

                def first(events, kind, role):
                    return next(
                        e["payload"]
                        for e in events
                        if e["kind"] == kind and e["payload"]["role"] == role
                    )

                attempt(
                    "native_system",
                    lambda e: e[0]["payload"]["meta"].update(native_system="changed"),
                )
                attempt(
                    "image_digest", lambda e: e[0]["payload"]["meta"].update(image_digest="changed")
                )
                attempt(
                    "solver_initial_tools",
                    lambda e: first(e, "request", "solver").update(tools=["changed"]),
                )
                attempt(
                    "provider_version",
                    lambda e: first(e, "response", "solver").update(version="changed"),
                )
                if any(e["kind"] == "request" and e["payload"]["role"] == "simulator" for e in tx):
                    attempt(
                        "simulator_system",
                        lambda e: first(e, "request", "simulator")["messages"][0].update(
                            content="changed"
                        ),
                    )
                if one:
                    break
    report = monitor.report()
    output = dict(
        completed=report["completed"],
        groups=report["task_groups"],
        replicated_groups=report["repeated_task_groups"],
        consistent=report["consistent"],
        missing_versions=report["missing_versions"],
        differences=Counter(x["field"] for x in report["differences"]),
        challenges=checks,
        detected=sum(checks.values()),
        scope="Compare fixed task inputs across conditions, independent of outcomes. Each challenge changes a field in a private in-memory copy for the comparison function only, leaving original hashes intact. Scripted actors.",
    )
    print(output)
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("sources", nargs="+", type=Path)
    cli.add_argument("--one", action="store_true")
    opts = cli.parse_args()
    result = verify(opts.sources, opts.one)
    with opts.out.open("x") as handle:
        handle.write(json.dumps(result, sort_keys=True, indent=2) + "\n")
    require(
        result["consistent"] and not result["missing_versions"],
        "Batch comparison failed. Inspect the stored differences.",
    )
