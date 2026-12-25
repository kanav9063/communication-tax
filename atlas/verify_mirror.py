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
            response["rows"][0]["scoreIds"] = []
        return response


def run(proc, journals):
    site = OfflineMirror(proc)
    total = 0
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        stages = [root / "initial", root / "scored"]
        for stage in stages:
            stage.mkdir()
        items = []
        for path in journals:
            with Ledger(path, read_only=True) as log:
                [(aid, lane, run, n)] = log.attempts()
                require(lane == "fixture" and n == 1, "Single scripted attempts only")
                tx = log.trace(aid)
                case = _projection(log, aid, tx, False)
                require(
                    case["status"] == "complete" and len(case["scores"]) == 10,
                    "Incomplete test fixture",
                )
                cell = tx[0]["payload"]["meta"]["assignment"]["cell"]
                items.append((cell, case))
                for stage, k in zip(stages, (3, 10)):
                    packet = dict(
                        schema=SCHEMA,
                        plan=plan_hash(),
                        cell=cell,
                        lane="pilot",
                        rows=[dict(case, scores=case["scores"][:k])],
                    )
                    private_write(stage / (cell + "." + digest(packet) + ".json"), packet)
        for i, folder in enumerate([*stages, stages[1]]):
            receipt = site.send(folder, "pilot")
            require(
                receipt["verified"] == len(items)
                and receipt["updates"] == (0 if i == 2 else len(items)),
                "Publisher count discrepancy",
            )
            total += receipt["verified"]
        for cell, row in items:
            params = urlencode(dict(lane="pilot", run=row["run"], attempt=1, cell=cell))
            require(site.request("/api/trace?" + params) == row, "Full readback failure")
        site.drop = True
        try:
            site.send(stages[1], "pilot")
        except SyncError as e:
            require("score IDs" in str(e), "Unexpected publisher failure")
        else:
            raise ValueError("Publisher ignored lost grades")
    return dict(
        cases=len(items),
        metadata_verified=total,
        score_ids=len(items) * 10,
        read_back=len(items),
        lost_scores_detected=True,
        site_writes=0,
        scope="Offline. Sealed events, a subsequent grade upload and an identical retry through the Python client into an in-memory JavaScript worker. Dropping score IDs from the readback correctly stopped the publisher.",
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
