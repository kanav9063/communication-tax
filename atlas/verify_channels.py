"""Check matched views and native SQL context rendering. Offline only."""

import json
import sys
from copy import deepcopy
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from comtax.ledger import digest
from comtax.plan import TASKS, require
from comtax.protocol import Clarifications, sql_views
from comtax.sql_catalog import registry


def run(root):
    renderer = (
        Environment(
            loader=FileSystemLoader(root / "hil-bench/hil_bench/templates"),
            undefined=StrictUndefined,
        )
        .get_template("problem_full_info.jinja2")
        .render
    )
    views = {}
    total = 0
    source = [deepcopy(registry(root)) for _ in range(2)]
    for name in TASKS["hil"]:
        obj = json.loads((root / "tasks/sql_tasks" / name / "blocker_registry.json").read_text())
        full = sql_views("sql", source[1][name], obj, renderer)
        hil = sql_views("hil", source[0][name], obj, renderer)
        a, b = full["solver_opening"], hil["solver_opening"]
        require(a.startswith(b) and a != b and "Additional Context" not in b, "Bad SQL context")
        require(
            len(full) == 1 and set(hil) == {"solver_opening", "judge_only"},
            "Unexpected information path",
        )
        facts = hil["judge_only"]
        one, two = Clarifications(facts), Clarifications(facts)
        for f in facts:
            raw = json.dumps({"blocker_key": f["id"]})
            require(
                [one.process(raw)["response"] for _ in range(3)]
                == [f["resolution"]] * 2 + ["irrelevant question"],
                "Incorrect answer cap",
            )
            require(two.process(raw)["response"] == f["resolution"], "Cross-run contamination")
            total += 1
        for bad in ['{"blocker_key":"comtax-unknown"}', "oops", "{}", "null"]:
            try:
                one.process(bad)
            except ValueError:
                continue
            raise AssertionError("Missing or malformed answer accepted")
        require(
            one.process('{"blocker_key":null}')["response"] == "irrelevant question", "Bad null"
        )
        views[name] = [digest(a), digest(b), digest(facts)]
    return dict(pairs=len(views), blockers=total, hash=digest(views), judge_calls=0)


if __name__ == "__main__":
    result = run(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(result)
