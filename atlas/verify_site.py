"""Produce offline test inputs. These lack a Site schema, lane or transport envelope."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.analysis import attach_metrics
from comtax.ledger import Ledger
from comtax.plan import require
from comtax.scoring import attach
from comtax.site import _projection


def project(paths, out):
    seen = 0
    with out.open("x", encoding="utf8") as stream, TemporaryDirectory(dir=out.parent) as tmp:
        for n_path, path in enumerate(paths):
            copy = Path(tmp) / (str(n_path) + ".sqlite")
            with Ledger(path, read_only=True) as source:
                source.backup(copy)
            with Ledger(copy) as log:
                for aid, lane, run, n in log.attempts():
                    require(lane == "fixture" and n == 1, "Scripted cases only")
                    tx = log.trace(aid)
                    require(tx[-1]["kind"] == "finish", "Unexpected fixture failure")
                    attach_metrics(log, aid)
                    attach(log, aid)
                    view = _projection(log, aid, tx, False)
                    require(
                        view["status"] == "complete" and len(view["scores"]) == 10,
                        "Projection failed",
                    )
                    require(
                        not any(
                            set(x) & {"text", "answer", "args", "body", "raw", "result", "content"}
                            for x in view["events"]
                        ),
                        "Private text reached an event-only record",
                    )
                    stream.write(
                        json.dumps({"test_only": True, "case": view}, sort_keys=True) + "\n"
                    )
                    seen += 1
    return seen


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("paths", type=Path, nargs="+")
    a = p.parse_args()
    print("Verified metadata for", project(a.paths, a.out), "fixture records")
