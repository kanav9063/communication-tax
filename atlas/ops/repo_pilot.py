"""Check a single qualified repository through the real transport boundary.

Default to a deterministic, fully offline fixture. A paid pilot requires an
explicit flag plus a validated provider probe and never enters study evidence.
"""

import argparse
import os
import re
import subprocess
import sys
from collections import deque
from pathlib import Path

from comtax.dispatch import endpoints, job_for
from comtax.fixture import call
from comtax.ledger import Ledger, digest
from comtax.plan import ROOT, by_id, read, require
from comtax.relay import serve
from comtax.release import LIMITS, code_receipt
from comtax.repository import qualified
from comtax.scripted_wire import reply
from comtax.site import private_write
from comtax.vertex import endpoint
from ops.intake import active
from ops.qualification import capacity
from ops.repo_controller import profile
from ops.worker import run_worker, verified_probes


class Fixture:
    scripted = True

    def __init__(self, row, *, test_loop=False):
        chat = row["setting"] == "dialogue"
        edit = row["arm"].endswith("-silent")
        # Neither fixture sees the reference patch. One leaves the repository
        # untouched. The other tests and edits a README so we can verify all
        # before/after evidence without changing the benchmark solution.
        check = "python -m pytest -q /tmp/test_smoke.py"
        script = (
            "cat > /tmp/test_smoke.py <<'PY'\n"
            "from pathlib import Path\n"
            "def test_sentinel():\n"
            "    assert 'Offline fixture sentinel' in Path('README.rst').read_text()\n"
            "PY"
        )
        steps = (
            [
                [call("ft1", "run_shell", command=script)],
                [call("ft2", "run_shell", command=check)],
                [
                    call(
                        "ft3",
                        "run_shell",
                        command="printf '\\nOffline fixture sentinel\\n' >> README.rst",
                    )
                ],
                [call("ft4", "run_shell", command=check)],
            ]
            if test_loop
            else [[call("f2", "run_shell", command="python -c 'print(1)'")]]
        )
        statement = "Only the README changed." if test_loop else "No change."

        self.actions = deque(
            [
                [call("f1", "run_shell", command="git status --short")],
                *(["What is the smallest example?"] if chat else []),
                *(["What example?"] if chat and edit else []),
                *(["A single input reproduces this."] if chat else []),
                *steps,
                [call("f3", "finish_work")],
                "I inspected the repository. " + statement,
                *([statement] if edit else []),
            ]
        )

    def post(self, model, body):
        return reply(endpoint(model)[0], self.actions.popleft())


def command(inputs, config, controls, output, number, paths, *, style=None):
    # The relay has the provider credentials. Only pass the paths needed to run
    # the offline controller. The checkout itself has no host mounts.
    libs = [str(ROOT), *(str(p.resolve(strict=True)) for p in paths)]
    home = output.resolve() / "controller-home"
    home.mkdir(mode=0o700, exist_ok=False)
    return [
        "timeout",
        "-k",
        "15",
        "7250",
        "env",
        "-i",
        "PATH=/usr/local/bin:/usr/bin:/bin",
        "HOME=" + str(home),
        "LANG=C.UTF-8",
        "PYTHONPATH=" + os.pathsep.join(libs),
        "PYTHONDONTWRITEBYTECODE=1",
        "POLARS_MAX_THREADS=2",
        *(["COMTAX_STYLE_FILE=" + str(style.resolve(strict=True))] if style else []),
        sys.executable,
        "-B",
        "-m",
        "ops.repo_controller",
        *(str(p.resolve()) for p in [inputs, config, controls, output]),
        str(number),
    ]


def offline(args, cmd, job, limits):
    row = by_id(args.run)
    client = Fixture(row, test_loop=args.test_loop)
    path = args.output / "run.sqlite"
    with (
        (args.output / "worker.log").open("xb") as log,
        subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log) as child,
    ):
        try:
            report = serve(child.stdout, child.stdin, path, job, client, limits)
        finally:
            child.stdin.close()
        require(child.wait(timeout=20) == 0 and not client.actions, "Unexpected fixture sequence")
    with Ledger(path, read_only=True) as source:
        require(
            report["status"] == "complete" and report["outcome"] == 0, "Expected unsolved fixture"
        )
        source.quick_check()
        source.backup(args.output / "copy.sqlite")
    with Ledger(args.output / "copy.sqlite", read_only=True) as copy:
        copy.quick_check()
        require(report["head"] == copy.trace(report["aid"])[-1]["hash"], "Fixture copy mismatch")
        if args.test_loop:
            from behavior.coding import describe
            from behavior.trace import Trace

            readings = describe(Trace(copy, copy.trace(report["aid"])))
            expected = {
                "edit_steps": 1,
                "tests_before_edit": 1,
                "tests_after_edit": 1,
                "reported_runs": 2,
                "reported_tests": 2,
                "tested_final": 1,
                "reran_failed_command": 1,
            }
            if row["setting"] == "dialogue":
                expected["dialogue_before_edit"] = 1
            for key, n in expected.items():
                require(readings["repo." + key]["value"] == n, "Missing coding evidence for " + key)
    result = dict(lane="fixture", run=args.run, head=report["head"], status="complete")
    private_write(args.output / "receipt.json", result)
    return result


def run(args):
    row = by_id(args.run)
    require(
        active(row)
        and row["method"] == "solver"
        and row["setting"] in {"verified", "dialogue", "opening", "pro"},
        "Unsupported coding route",
    )
    cfg = profile(args.config, args.number)
    require(
        2 <= args.worker <= 5 and args.output.parent.is_dir(), "Missing assigned worker or scratch"
    )
    capacity(args.output.parent, 1, cfg.memory)
    identity, receipt = qualified(args.inputs, row["setting"], row["task"], cfg, args.controls)
    paid = args.authorized_live_pilot
    lane = "pilot" if paid else "fixture"
    require(
        not args.test_loop or (not paid and row["task"].startswith("astropy__")),
        "Test loop is an offline Astropy control only",
    )
    if paid:
        require(
            args.approval and re.fullmatch(r"[0-9a-f]{40}", args.revision) and args.probes,
            "Missing pilot authorization",
        )
        probes = verified_probes(row, args.probes)
    else:
        probes = {}
    metadata = dict(
        approval_id=args.approval if paid else "offline",
        git_sha=args.revision,
        worker=args.worker,
        probes=probes,
        benchmark_rev=digest(identity),
        image_digest=cfg.image,
        controls=digest(receipt),
        run_config=digest(read("transport.json")),
        operator_runtime=code_receipt(),
        purpose="Exclude from study results",
    )
    job = job_for(args.run, lane, metadata)
    args.output.mkdir(mode=0o700, exist_ok=False)
    cmd = command(args.inputs, args.config, args.controls, args.output, args.number, args.library)
    private_write(args.output / "job.json", job)
    limits = {model: 2 * LIMITS[row["setting"]] + 8 for model in endpoints(row)}
    return (run_worker if paid else offline)(args, cmd, job, limits)


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run")
    for name in ("output", "inputs", "config", "controls"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--number", required=True, type=int)
    cli.add_argument("--worker", required=True, type=int)
    cli.add_argument("--library", action="append", type=Path, default=[])
    cli.add_argument("--probes", type=Path)
    cli.add_argument("--revision", default="")
    cli.add_argument("--approval", default="")
    cli.add_argument(
        "--test-loop",
        action="store_true",
        help="Offline negative control with test, edit and rerun",
    )
    cli.add_argument("--authorized-live-pilot", action="store_true")
    result = run(cli.parse_args())
    print(result["lane"], result["run"], result.get("status") or result["audit"]["status"])


if __name__ == "__main__":
    main()
