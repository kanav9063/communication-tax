"""Small isolated grader contract test. This never executes submitted code.
Does not claim SWE-bench compatibility. Use the official harnesses in new sandboxes.
"""

import difflib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from comtax.ledger import digest
from comtax.plan import require

ORIGINAL = "def subtotal(values):\n    return sum(values) or None\n"
TESTS = {
    "regression": "from example import subtotal\nassert subtotal([1,2])==3\n",
    "target": "from example import subtotal\nassert subtotal([])==0\n",
}
CASES = {
    "original": None,
    "fix": "return sum(values)",
    "regression": "return 0",
    "incomplete": "return sum(values) or -1",
    "bad_patch": "invalid",
}


def run_one(name):
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        file = root / "example.py"
        file.write_text(ORIGINAL)
        test = {k: False for k in TESTS}

        def run(cmd, **kw):
            return subprocess.run(
                cmd,
                cwd=root,
                env={
                    "PATH": "/usr/bin:/bin",
                    "HOME": workspace,
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "GIT_CONFIG_NOSYSTEM": "1",
                },
                capture_output=True,
                text=True,
                timeout=6,
                **kw,
            )

        patch = ""
        if CASES[name]:
            target = "def subtotal(values):\n    " + CASES[name] + "\n"
            patch = (
                "no patch\n"
                if name == "bad_patch"
                else "".join(
                    difflib.unified_diff(
                        ORIGINAL.splitlines(True),
                        target.splitlines(True),
                        "a/example.py",
                        "b/example.py",
                    )
                )
            )
            result = run(["git", "apply", "-"], input=patch)
            if result.returncode:
                return {"status": "apply_failed", "patch": digest(patch), "tests": None}
            require(file.read_text() == target, "Wrong patch")
        for k, code in TESTS.items():
            result = run([sys.executable, "-B", "-c", code])
            require(
                result.returncode == 0 or "AssertionError" in result.stderr, "Test runner failed"
            )
            test[k] = result.returncode == 0
        return {
            "status": "success" if all(test.values()) else "tests_failed",
            "patch": digest(patch),
            "tests": test,
        }


if __name__ == "__main__":
    names = tuple(CASES) if "--all" in sys.argv else ("fix",)
    all_runs = {k: run_one(k) for k in names}
    require(all_runs["fix"]["status"] == "success", "Reference failed")
    if "original" in all_runs:
        require(
            all_runs["original"]["tests"]
            == all_runs["incomplete"]["tests"]
            == dict(target=False, regression=True),
            "Target did not discriminate",
        )
        require(
            all_runs["regression"]["tests"] == dict(target=True, regression=False),
            "Missed regression",
        )
        require(all_runs["bad_patch"]["status"] == "apply_failed", "Bad patch passed")
    print(
        json.dumps(
            dict(kind="scripted Python fixture", runs=all_runs, native_swe_runs=0),
            sort_keys=True,
            indent=2,
        )
    )
