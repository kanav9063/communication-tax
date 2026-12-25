"""SWE-bench Verified 4.1.0 score semantics and held-out record boundaries.
Real tasks and test lists. Synthetic test status maps. Does not run a repository.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType

from comtax.ledger import digest
from comtax.plan import TASKS, read, require
from comtax.protocol import grade_tests, issue_view, lock


def grading_only(folder):
    """Load upstream scoring and constants. Do not import its Docker stack or run hidden tests."""
    path = folder / "swebench/harness"
    require(
        hashlib.sha256((path / "grading.py").read_bytes()).hexdigest()
        == "88fc500ebaf692a53457149cec24dcf82dfa2d48f98021a894a087d275f61df4",
        "Unexpected Verified grading version",
    )
    for name, root in [("swebench", path.parent), ("swebench.harness", path)]:
        pkg = ModuleType(name)
        pkg.__path__ = [str(root)]
        sys.modules[name] = pkg
    # Type annotation and registry used only for log parsing. We use score maps, never logs here.
    spec = ModuleType("swebench.harness.test_spec.test_spec")
    spec.TestSpec = object
    parser = ModuleType("swebench.harness.log_parsers")
    parser.MAP_REPO_TO_PARSER = {}
    sys.modules[spec.__name__] = spec
    sys.modules[parser.__name__] = parser
    import swebench.harness.grading as g

    return g


def reject(func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except ValueError:
        return 1
    raise AssertionError("Mutation reached evaluation")


def verify(folder, n):
    import polars as pl

    g = grading_only(folder)
    checks = read("source-receipt.json")["inputs"]
    corpus = {}
    for k in ["verified", "dialogue"]:
        path = folder / (k + ".parquet")
        require(
            hashlib.sha256(path.read_bytes()).hexdigest() == checks[path.name], "SWE source drift"
        )
        corpus[k] = {r["instance_id"]: r for r in pl.read_parquet(path).to_dicts()}
    stats = Counter()
    hashes = {}
    for i in TASKS["verified"][: n or None]:
        spec = lock()[i]
        x, y = corpus["verified"][i], corpus["dialogue"][i]
        require(spec["repo"] not in g.FAIL_ONLY_REPOS, "Unexpected fail-only grading")
        for setting in ("verified", "opening", "dialogue"):
            r = x if setting == "verified" else y
            context = issue_view(setting, r)
            require(
                set(context)
                == (
                    {"solver_opening", "simulator_only"}
                    if setting == "dialogue"
                    else {"solver_opening"}
                ),
                "Unexpected visible key",
            )
            poison = dict(
                r,
                patch="forbidden",
                test_patch="forbidden",
                PASS_TO_PASS="forbidden",
                FAIL_TO_PASS="forbidden",
                hints_text="forbidden",
                draft_problem_statement="forbidden",
            )
            require(context == issue_view(setting, poison), "Evaluation data leaked")
            stats["views"] += 1
            for field in [
                "repo",
                "base_commit",
                "environment_setup_commit",
                "problem_statement",
            ] + (["full_problem_statement", "persona"] if setting == "dialogue" else []):
                stats["routing_rejections"] += reject(
                    issue_view, setting, dict(r, **{field: "changed"})
                )
        tests = {k: json.loads(x[k]) for k in ("FAIL_TO_PASS", "PASS_TO_PASS")}
        common = dict(base=spec["base"], applied=True, completed=True, clean_checkout=True)
        target = tests["FAIL_TO_PASS"][0]
        status = {k: "PASSED" for items in tests.values() for k in items}
        stats["target_tests"] += len(tests["FAIL_TO_PASS"])
        stats["regression_tests"] += len(tests["PASS_TO_PASS"])
        variants = [
            status,
            {**status, target: "FAILED"},
            {**status, target: "XFAIL"},
            {**status, target: "ERROR"},
        ]
        if tests["PASS_TO_PASS"]:
            variants.append({**status, tests["PASS_TO_PASS"][0]: "FAILED"})
        for sample in variants:
            check = grade_tests(i, tests, sample, **common)
            native = g.get_resolution_status(g.get_eval_tests_report(sample, tests))
            require(
                check["pass"] == (native == g.ResolvedStatus.FULL.value),
                "Disagreement with upstream",
            )
            stats["native_status_maps"] += 1
        missing = dict(status)
        del missing[target]
        stats["scorer_rejections"] += reject(grade_tests, i, tests, missing, **common)
        stats["scorer_rejections"] += reject(
            grade_tests, i, tests, {**status, target: "SKIPPED"}, **common
        )
        stats["scorer_rejections"] += reject(
            grade_tests, i, dict(tests, FAIL_TO_PASS=[]), status, **common
        )
        for mutation in [dict(base="wrong"), dict(clean_checkout=False), dict(completed=False)]:
            stats["scorer_rejections"] += reject(
                grade_tests, i, tests, status, **{**common, **mutation}
            )
        hashes[i] = digest(tests)
        stats["issues"] += 1
    return dict(
        scope="Real Verified test identities with synthetic outcomes. No repository tests executed.",
        counts=dict(stats),
        tests_digest=digest(hashes),
        grader="swebench 4.1.0",
        native_repository_runs=0,
    )


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]), int(sys.argv[2]))
    print(json.dumps(result))
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
