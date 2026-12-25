"""Generate the official evaluation script and read synthetic logs with genuine test IDs.

No target checkout is run. These checks cannot establish that the dependency image works.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comtax.ledger import digest
from comtax.plan import TASKS, require
from comtax.swe_eval import PIN, commands, descriptor, parse, upstream


def line(repo, test, ok):
    if repo == "django/django":
        return test + " ... " + ("ok" if ok else "FAIL")
    if repo == "sympy/sympy":
        return test + (" ok" if ok else " F")
    return ("PASSED " if ok else "FAILED ") + test


def exercise(root, n):
    grader, c, _ = upstream(root)
    counts = Counter()
    scripts = {}
    failures = []
    for task in TASKS["verified"][: n or None]:
        script = commands(root, task)
        row, spec, tests = descriptor(root, task)
        scripts[task] = digest(script)
        counts["commands"] += 1
        index = list(dict.fromkeys(tests["FAIL_TO_PASS"] + tests["PASS_TO_PASS"]))
        require(
            index and len(index) == sum(map(len, tests.values())),
            "Overlapping or duplicate test IDs",
        )
        counts["ids"] += len(index)

        def lines(failed=None):
            return "\n".join(line(spec.repo, t, t != failed) for t in index)

        def wrap(body):
            return "\n".join(
                ["+ : '" + c.START_TEST_OUTPUT + "'", body, "+ : '" + c.END_TEST_OUTPUT + "'"]
            )

        for bad in (None, index[0], index[-1]):
            text = wrap(lines(bad))
            try:
                result = parse(root, task, text)
            except ValueError as exc:
                missing = set(index) - set(grader.MAP_REPO_TO_PARSER[spec.repo](lines(bad), spec))
                failures.append((task, str(exc), len(missing), list(sorted(missing))[:1]))
                break
            require(result["reward"] == int(bad is None), "Incorrect deliberate failure")
            counts["logs"] += 1
        for defect in [
            lines(),
            wrap(""),
            wrap(lines()) * 2,
            wrap(lines()).replace(c.END_TEST_OUTPUT, ""),
            wrap(lines()) + c.TESTS_TIMEOUT,
            lines() + "\n" + wrap(""),
        ]:
            try:
                parse(root, task, defect)
            except ValueError:
                counts["rejected"] += 1
            else:
                raise AssertionError("Invalid log accepted")
    require(not failures, str(failures))
    return dict(
        code=PIN,
        counts=dict(counts),
        scripts=scripts,
        repository_runs=0,
        scope="Official evaluation scripts and log parser, simulated statuses for the actual test IDs.",
    )


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root", type=Path)
    args.add_argument("output", type=Path)
    args.add_argument("--all", action="store_true")
    a = args.parse_args()
    result = exercise(a.root, 0 if a.all else 1)
    print(result["counts"])
    with a.output.open("x") as out:
        out.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
