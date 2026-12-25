"""Check each pinned HARD-51 input byte and exercise native status rules on synthetic maps."""

import ast
import hashlib
import json
import sys
import tomllib
from collections import Counter
from pathlib import Path

from comtax.adapters.swe import pro_manifest, pro_task
from comtax.ledger import digest
from comtax.plan import TASKS, require
from comtax.pro import check_status, targets


def validate(root, n):
    manifest = pro_manifest()
    ids = (root / "hard51_ids.txt").read_bytes()
    require(
        hashlib.sha256(ids).hexdigest() == manifest["hard51_ids.txt"]
        and sorted(ids.decode().splitlines()) == TASKS["pro"],
        "Invalid HARD-51 source",
    )
    stats = Counter()
    hashes = {}
    variants = set()
    for task in TASKS["pro"][: n or None]:
        opening, ref = pro_task(root, task)
        folder = root / "tasks" / task
        meta = tomllib.loads((folder / "task.toml").read_text())
        require(meta["task"]["name"] == "swebench-pro/" + task, "Task name mismatch")
        tag = meta["environment"]["docker_image"]
        require(
            tag.endswith(":" + task) and tag in (folder / "environment/Dockerfile").read_text(),
            "Image tag drift",
        )
        require(meta["agent"]["network_mode"] == "no-network", "Worker network contract changed")
        stats["upstream_public_verifier"] += meta["verifier"]["network_mode"] == "public"
        require(
            meta["environment"]["memory_mb"] == 4096
            and meta["environment"]["cpus"] == 1
            and meta["agent"]["timeout_sec"] == 3000
            and meta["verifier"]["timeout_sec"] == 3000,
            "Recalculate resources",
        )
        config = json.loads((folder / "tests/config.json").read_text())
        selectors = targets(config)
        stats["tasks"] += 1
        for key, names in selectors.items():
            stats[key] += len(names)
            stats["empty_" + key] += not names
        stats["encoded_targets"] += isinstance(config["fail_to_pass"], str)
        script = (folder / "tests/test.sh").read_text()
        variants.add(digest(script))
        start = script.index("fail_to_pass_raw =")
        end = script.index("success = all_required <= passed_tests", start) + len(
            "success = all_required <= passed_tests"
        )
        # Only the status calculation from a file already matched byte-for-byte to the release.
        grade = compile(script[start:end], "<upstream status calculation>", "exec")
        case = selectors["fail_to_pass"][0]
        t = set(selectors["fail_to_pass"] + selectors["pass_to_pass"])
        for fail in (None, case):
            sample = {
                "tests": [
                    dict(name=k, status="FAILED" if k == fail else "PASSED") for k in sorted(t)
                ]
            }
            ctx = dict(
                config=config,
                results=sample,
                ast=ast,
                json=json,
                __builtins__={
                    "str": str,
                    "isinstance": isinstance,
                    "list": list,
                    "set": set,
                    "ValueError": ValueError,
                    "SyntaxError": SyntaxError,
                },
            )
            exec(grade, ctx)
            require(
                ctx["success"] == check_status(config, sample)["pass"] == (fail is None),
                "Scorer mismatch",
            )
            stats["native_status_maps"] += 1
        for bad in [
            {"tests": []},
            {"tests": sample["tests"] + [dict(name=case, status="PASSED")]},
            {"tests": [v for v in sample["tests"] if v["name"] != case]},
        ]:
            try:
                check_status(config, bad)
            except ValueError:
                stats["malformed_rejected"] += 1
            else:
                raise ValueError("Bad grading evidence accepted")
        hashes[task] = [ref, digest(opening), digest(selectors), digest(tag)]
    return dict(
        counts=dict(stats),
        files=1 + 10 * stats["tasks"],
        identity=digest(hashes),
        upstream_scripts=len(variants),
        native_repository_runs=0,
        scope="Pinned inputs and status functions. No Docker image pull or hidden test execution.",
    )


if __name__ == "__main__":
    r = validate(Path(sys.argv[1]), int(sys.argv[2]))
    print(json.dumps(r))
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(json.dumps(r, indent=2, sort_keys=True) + "\n")
