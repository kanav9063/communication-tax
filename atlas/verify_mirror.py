"""Exercise the Python publisher and the JavaScript receiver together with no network.

Only scripted journals are accepted. The test web server is in memory with
no listener, and has no service credential. It exits when this process exits.
"""

import argparse
import base64
import json
from pathlib import Path
from subprocess import PIPE, Popen
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from comtax.activity import attach
from comtax.batch_receipt import build
from comtax.inspect_batch import roster
from comtax.ledger import Ledger, digest, wire
from comtax.plan import require
from comtax.publish import PrivateMirror, SyncError
from comtax.routing import plan_hash
from comtax.site import SCHEMA, _projection, private_write


class OfflineMirror(PrivateMirror):
    def __init__(self, proc):
        self.harness = proc
        self.drop = False

    def request(self, path, packet=None):
        payload = base64.b64encode(packet).decode() if packet else None
        self.harness.stdin.write(wire(dict(path=path, payload=payload)) + b"\n")
        self.harness.stdin.flush()
        status, response = json.loads(self.harness.stdout.readline())
        require(status in (200, 201), "Unexpected private site response " + str(status))
        if self.drop and path.startswith("/api/cell?"):
            response["rows"][0][self.drop] = [] if self.drop == "scoreIds" else {}
        return response


def run(proc, journals):
    site = OfflineMirror(proc)
    total = 0
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        stages = [root / "initial", root / "scored", root / "activities"]
        for stage in stages:
            stage.mkdir()
        items = []
        for index, path in enumerate(journals):
            cloned = root / (str(index) + ".sqlite")
            with Ledger(path, read_only=True) as original:
                original.backup(cloned)
            with Ledger(cloned) as log:
                [(aid, lane, run, n)] = log.attempts()
                require(lane == "fixture" and n == 1, "Single scripted attempts only")
                tx = log.trace(aid)
                case = _projection(log, aid, tx, False)
                require(
                    case["status"] == "complete" and len(case["scores"]) == 10,
                    "Incomplete test fixture",
                )
                attach(log, aid)
                updated = _projection(log, aid, tx, False)
                require(
                    {**updated, "scores": []} == {**case, "scores": []},
                    "Regrading changed the trace",
                )
                old_ids = {s["id"] for s in case["scores"]}
                case["scores"].extend(s for s in updated["scores"] if s["id"] not in old_ids)
                cell = tx[0]["payload"]["meta"]["assignment"]["cell"]
                items.append((cell, case))
                for stage, k in zip(stages, (3, 10, len(case["scores"]))):
                    packet = dict(
                        schema=SCHEMA,
                        plan=plan_hash(),
                        cell=cell,
                        lane="pilot",
                        rows=[dict(case, scores=case["scores"][:k])],
                    )
                    private_write(stage / (cell + "." + digest(packet) + ".json"), packet)
        previous = None
        invalidated = 0
        selected = roster(model="all")
        for i, folder in enumerate([*stages, stages[-1]]):
            receipt = site.send(folder, "pilot")
            require(
                receipt["verified"] == len(items)
                and receipt["updates"]
                == (
                    0
                    if i == 3
                    else sum(len(v["scores"]) > 10 for _, v in items)
                    if i == 2
                    else len(items)
                ),
                "Publisher count discrepancy",
            )
            total += receipt["verified"]
            if previous:
                old = site.request("/api/status")["reviews"]["pilot/all/all"]
                require(
                    old["current"] == (i == 3 or not receipt["updates"]),
                    "Review freshness mismatch",
                )
                if not old["current"]:
                    try:
                        site.review(previous, "pilot")
                    except ValueError as exc:
                        require("409" in str(exc), "Incorrect stale rejection")
                        invalidated += 1
                    else:
                        raise ValueError("Site accepted an obsolete review")
            expected = len(selected["runs"])
            proof = dict(
                expected=expected,
                lane="pilot",
                unplanned=[],
                quarantined=[],
                attempts={"complete": len(items)},
                status=dict(complete=len(items), missing=expected - len(items)),
                queue=["fixture"],
                pending=["fixture"],
                rejected=[],
                consistency={"differences": []},
                review_complete=False,
            )
            k = [3, 10, None, None][i]
            heads = [
                ["pilot:" + row["run"] + ":1", row["head"], [s["id"] for s in row["scores"][:k]]]
                for _, row in items
            ]
            packet = build(selected, "pilot", proof, heads)
            previous = root / f"summary-{i}.json"
            private_write(previous, packet)
            checked = site.review(previous, "pilot")
            require(
                checked["current"] and not checked["finished"] and checked["pending"] == 1,
                "Review state mismatch",
            )
            require(
                site.review(previous, "pilot")["status"] == "unchanged", "Review was not idempotent"
            )
            bad = root / f"unknown-{i}.json"
            private_write(bad, dict(packet, notes="private text"))
            try:
                site.review(bad, "pilot")
            except SyncError:
                pass
            else:
                raise ValueError("Publisher accepted a forbidden review field")
        for cell, row in items:
            params = urlencode(dict(lane="pilot", run=row["run"], attempt=1, cell=cell))
            require(site.request("/api/trace?" + params) == row, "Full readback failure")
        for field in ("scoreIds", "diagnostics"):
            site.drop = field
            try:
                site.send(stages[-1], "pilot")
            except SyncError as e:
                require("score IDs" in str(e), "Unexpected publisher failure")
            else:
                raise ValueError("Publisher ignored lost " + field)
    return dict(
        cases=len(items),
        metadata_verified=total,
        score_ids=sum(len(v["scores"]) for _, v in items),
        lost_diagnostics_detected=True,
        read_back=len(items),
        lost_scores_detected=True,
        stale_review_rejections=invalidated,
        review_reopens=4,
        site_writes=0,
        scope="Offline. Sealed events, two rounds of later grades and an identical retry through the Python client into an in-memory JavaScript worker. Dropping score IDs or measures from the readback correctly stopped the publisher. The review changed to stale after each new group of scores and the previous receipt was rejected.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("journals", type=Path, nargs="+")
    p.add_argument("--node", default="node")
    args = p.parse_args()
    with Popen([args.node, "web/test-publisher.mjs"], stdin=PIPE, stdout=PIPE) as proc:
        result = run(proc, args.journals)
        proc.stdin.close()
        require(proc.wait(timeout=20) == 0, "Bridge did not close")
    with args.out.open("xb") as f:
        f.write(wire(result) + b"\n")
    print(result)
