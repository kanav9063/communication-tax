"""Cross-solver check for the scripted load rehearsal. Never approves a campaign."""

import argparse
import json
from pathlib import Path

from comtax.inspect_batch import complete_batch, roster
from comtax.plan import SETTINGS, TASKS, require
from comtax.site import private_write


def verify(folder, work, setting=None):
    files = sorted(folder.glob("split-*-*.sqlite"))
    require(len(files) > 1, "Provide all cold fixture shards")
    work.mkdir(mode=0o700, exist_ok=False)
    spec = roster(model="all", setting=setting)
    manifest = work / "roster.json"
    private_write(manifest, spec)
    out = work / "combined"
    proof = complete_batch(files, manifest, out, "fixture")
    report = json.loads((out / "census.json").read_bytes())
    checks = report["consistency"]
    status = report["status"]
    n = len(spec["runs"])
    groups = sum(len(TASKS[s]) for s in SETTINGS if not setting or s == setting)
    require(
        not proof["missing"]
        and not proof["reviewed"]
        and not proof["review_complete"]
        and checks["consistent"]
        and not checks["differences"]
        and checks["completed"] == status["complete"] == n
        and checks["task_groups"] == checks["repeated_task_groups"] == groups
        and not report["quarantined"]
        and not report["unplanned"]
        and report["pending"],
        "Combined fixture audit incomplete or incorrectly cleared",
    )
    return dict(
        setting=setting or "all",
        roster=proof["roster"],
        assigned=n,
        task_settings=groups,
        consistent=checks["consistent"],
        shards=len(files),
        required=proof["required"],
        reviewed=proof["reviewed"],
        independent=status["independent"],
        conditional=status.get("derivative", 0),
        scope="Joint scripted load review across solvers. Fixture fields only. No model responses or human ratings.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--setting", choices=list(SETTINGS))
    a = p.parse_args()
    result = verify(a.folder, a.out, a.setting)
    private_write(a.out / "summary.json", result)
    print(result)
