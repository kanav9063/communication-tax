"""Rehearse issue qualification on real manifests with scripted test output only.

Commands and parsers use pinned sources. No image is started or qualified here.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax.adapters.swe import check_grade
from comtax.checkout import Config
from comtax.ledger import digest, wire
from comtax.plan import TASKS, require
from comtax.pro import targets
from comtax.protocol import lock
from comtax.repository import confirm, exercise, replay_receipt, test_patch, validate
from comtax.swe_eval import descriptor, upstream
from verify_parsers import line


def outputs(root, setting, task, pass_all):
    if setting == "pro":
        cfg = json.loads((root / "pro-snapshot/tasks" / task / "tests/config.json").read_bytes())
        indices = targets(cfg)
        expected = set(indices["fail_to_pass"])
        tests = sorted(set(indices["pass_to_pass"]) | expected)
        return dict(
            tests=[
                dict(name=t, status="PASSED" if t not in expected or pass_all else "FAILED")
                for t in tests
            ]
        )
    g, c, _ = upstream(root)
    _, spec, tests = descriptor(root, task)
    expected = set(tests["FAIL_TO_PASS"])
    entries = [
        line(spec.repo, v, pass_all or v not in expected)
        for v in tests["FAIL_TO_PASS"] + tests["PASS_TO_PASS"]
    ]
    return "\n".join(
        ["+ : '" + c.START_TEST_OUTPUT + "'", *entries, "+ : '" + c.END_TEST_OUTPUT + "'"]
    )


def mock_boxes(root, setting, task):
    base = "4" * 40 if setting == "pro" else lock()[task]["base"]

    class Script:
        def __init__(self, cfg, scratch, *, verifier):
            self.cid = digest(str(cfg.number))
            self.cfg = cfg
            self.verifier = verifier
            self.files = {}
            self.patched = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def git(self, *args):
            require(args[0] in ("rev-parse", "status"), "Unexpected git call")
            return base if args[0] == "rev-parse" else ""

        def checked(self, argv, **opts):
            if argv[0] == "cat":
                return self.files[argv[1]]
            if "data" in opts:
                self.files[argv[-1]] = opts["data"]
                return ""
            return self.cfg.workdir

        def call(self, argv, **opts):
            if argv[0] == "/usr/bin/git":
                require("apply" in argv and opts["data"], "Unexpected patch setup")
                self.patched = True
                return {"status": 0}
            outcome = outputs(root, setting, task, self.patched)
            if setting == "pro":
                require(
                    len(self.files) == 5 and argv[-1] == "/tests/test.sh", "Incomplete Pro assets"
                )
                for k, v in {
                    "reward.txt": str(int(self.patched)),
                    "output.json": json.dumps(outcome),
                    "run-script-stdout.txt": "scripted",
                    "run-script-stderr.txt": "",
                }.items():
                    self.files["/logs/verifier/" + k] = v
                return dict(status=int(not self.patched), stdout="scripted", stderr="")
            require(opts["merged"] and "git apply" in opts["data"], "Verified command mismatch")
            return dict(status=0, stdout=outcome, stderr="")

    return Script


def replay(root, limit):
    n = Counter()
    rows = []
    for setting in ("verified", "pro"):
        for task in TASKS[setting][: limit or None]:
            logs = {}
            cfg = Config(
                "sha256:" + "5" * 64,
                "codex-scripted",
                1,
                "/app" if setting == "pro" else "/testbed",
                "1000:1000",
                memory=4,
            )
            factory = mock_boxes(root, setting, task)
            r = exercise(
                root, setting, task, cfg, None, lambda k, d: logs.update({k: d}), factory=factory
            )
            require(r["scripted"], "Fixture may never qualify a real image")
            n[setting] += 1
            n["target_tests"] += r["targets"]
            n["regression_tests"] += r["regressions"]
            x, y = logs["unchanged"], logs["reference"]
            replay_receipt(root, setting, task, r, x, y)
            n["control_replays"] += 2
            forged = dict(y, stdout="changed")
            if setting == "pro":
                forged["native_logs"] = dict(y["native_logs"], **{"reward.txt": "0"})
            changed = dict(r, checks=[digest(x), digest(forged)])
            for fn in (
                lambda: replay_receipt(root, setting, task, changed, x, forged),
                lambda: validate(root, setting, task, cfg, r),
                lambda: confirm(setting, x, dict(y, base="changed")),
                lambda: confirm(setting, x, dict(y, evaluator=x["evaluator"])),
                lambda: confirm(setting, dict(x, reward=1), y),
                lambda: confirm(setting, x, dict(y, reward=0)),
            ):
                try:
                    fn()
                except ValueError:
                    n["rejections"] += 1
                else:
                    raise AssertionError("Bad qualification accepted")
            with factory(cfg, None, verifier=True) as box:
                missing = test_patch(root, box, setting, r["identity"], "", {})
                result, why = check_grade(setting, task, missing, "", r["identity"])
                require(result == 0 and not why["executed"], "Misgraded empty patch")
                n["empty_patches"] += 1
            rows.append([task, r["checks"]])
    return dict(
        counts=dict(n),
        digest=digest(rows),
        real_images=0,
        scope="Pinned inputs and scripted outputs through the offline qualification protocol. No real issues ran and no images qualified.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    report = replay(args.root, 0 if args.all else 1)
    with args.out.open("xb") as f:
        f.write(wire(report) + b"\n")
    print(report)
