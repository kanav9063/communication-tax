"""Qualify one already-prepared, locally pinned offline issue image.

No model calls, no pulls, no registry probes and no network-enabled containers.
Use an isolated operator environment with access only to the task's own images.
"""

import argparse
import json
import os
from pathlib import Path

from comtax.checkout import Config
from comtax.ledger import check_clean, wire
from comtax.plan import TASKS, require
from comtax.repository import exercise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("setting", choices=["pro", "verified"])
    p.add_argument("task")
    p.add_argument(
        "config",
        type=Path,
        help="JSON containing the checkout.Config fields and two available consecutive indices starting at number",
    )
    p.add_argument("out", type=Path)
    a = p.parse_args()
    os.umask(0o077)
    require(a.task in TASKS[a.setting], "Not in the pinned plan")
    config = Config(**json.loads(a.config.read_bytes()))
    config.check()
    a.out.mkdir(mode=0o700, exist_ok=False)

    def save(key, data):
        check_clean(data)
        with (a.out / (key + ".json")).open("xb") as f:
            f.write(wire(data) + b"\n")
            f.flush()
            os.fsync(f.fileno())

    result = exercise(a.root, a.setting, a.task, config, a.out, save)
    save("qualification", result)
    print(
        json.dumps(
            dict(
                task=a.task,
                targets=result["targets"],
                regressions=result["regressions"],
                control_checks=2,
            )
        )
    )


if __name__ == "__main__":
    main()
