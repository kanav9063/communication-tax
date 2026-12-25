"""Check official HARD-51 harnesses against absent or uninformative test output.

Run in an offline scratch sandbox with only the pinned Pro release and this code.
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from comtax.adapters.swe import pro_task
from comtax.plan import TASKS, require
from comtax.pro import check_status


def run(root, limit):
    counts = Counter()
    for task in TASKS["pro"][: limit or None]:
        pro_task(root, task)
        p = root / "tasks" / task
        for name in ("tests/test.sh", "tests/run_script.sh", "solution/solve.sh"):
            shell = subprocess.run(
                ["/bin/bash", "-n", str(p / name)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=8,
            )
            require(
                shell.returncode == 0 and not shell.stderr,
                "Malformed test or reference script " + task,
            )
            counts["syntax"] += 1
        cfg = json.loads((p / "tests/config.json").read_bytes())
        for out, err in [("", ""), ("collected 0 items\n", "No tests ran.\n")]:
            with TemporaryDirectory() as d:
                files = [Path(d) / name for name in ("stdout", "stderr", "report.json")]
                files[0].write_text(out)
                files[1].write_text(err)
                test = subprocess.run(
                    [sys.executable, "-I", "-B", str(p / "tests/parser.py"), *map(str, files)],
                    cwd=d,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=12,
                )
                counts["probes"] += 1
                if test.returncode != 0 or not files[2].exists():
                    counts["parser_refused"] += 1
                    continue
                read = json.loads(files[2].read_bytes())
                try:
                    valid = check_status(cfg, read)
                except (KeyError, ValueError):
                    counts["insufficient_evidence"] += 1
                else:
                    require(not valid["pass"], "Empty test log produced a passing result")
                    counts["non_passing"] += 1
        counts["tasks"] += 1
    return dict(
        counts=dict(counts),
        repository_runs=0,
        scope="Shell syntax and official parsers on empty or inconclusive output. No checkout tests.",
    )


if __name__ == "__main__":
    results = run(Path(sys.argv[1]), int(sys.argv[2]))
    print(results)
    with open(sys.argv[3], "x") as f:
        f.write(json.dumps(results, indent=2, sort_keys=True) + "\n")
