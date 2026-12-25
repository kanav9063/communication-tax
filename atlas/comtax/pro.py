"""Independent accounting for the pinned Pro V2 HARD-51 test reports."""

import ast
import json

from .plan import require


def names(raw):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = ast.literal_eval(raw)
    require(
        isinstance(raw, list) and all(type(t) is str and t.strip() for t in raw),
        "Malformed Pro test selectors",
    )
    require(len(raw) == len(set(raw)), "Unexpected duplicate test name")
    return raw


def targets(config):
    sets = {
        k: names(config[k]) for k in ["fail_to_pass", "pass_to_pass", "selected_test_files_to_run"]
    }
    require(
        sets["fail_to_pass"] and sets["selected_test_files_to_run"],
        "No Pro target tests or runner selection",
    )
    return sets


def check_status(config, result):
    selectors = targets(config)
    statuses = result["tests"]
    require(isinstance(statuses, list) and statuses, "Missing Pro report")
    seen = {}
    for test in statuses:
        require(
            isinstance(test, dict) and type(test.get("name")) is str and test["name"].strip(),
            "Unnamed test",
        )
        name = test["name"]
        require(isinstance(test.get("status"), str) and test["status"], "Empty test status")
        seen.setdefault(name, set()).add(test["status"])
    report = {}
    for key in ("fail_to_pass", "pass_to_pass"):
        ids = selectors[key]
        require(set(ids) <= seen.keys(), "Required Pro test missing from parser output")
        require(all(len(seen[name]) == 1 for name in ids), "Conflicting Pro test statuses")
        require(
            all(seen[name] <= {"PASSED", "FAILED", "ERROR"} for name in ids),
            "Skipped or unknown Pro test status",
        )
        report[key] = dict(n=len(ids), passed=sum("PASSED" in seen[name] for name in ids))
    report["pass"] = all(v["n"] == v["passed"] for v in report.values())
    return report
