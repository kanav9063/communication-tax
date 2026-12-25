"""HiL SQL. Run the upstream grader on the reference, a wrong answer and an empty submission.
Requires pandas and an isolated, read-only checkout. Do not execute model SQL on the host.
"""

import hashlib
import json
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

from comtax.ledger import digest
from comtax.plan import TASKS, require
from comtax.sql_catalog import registry


def run(root, limit):
    sys.path.insert(0, str(root / "hil-bench/hil_bench/utils"))
    import calculate_sql_pass_at_1 as grader

    cases = [deepcopy(registry(root)) for _ in range(2)]
    require(set(cases[0]) == set(cases[1]) == set(TASKS["hil"]), "Mismatched SQL IDs")
    cnt, drift = Counter(), []
    identities = {}
    for ident in TASKS["hil"][: limit or None]:
        task_path = root / "tasks/sql_tasks" / ident
        for row in [c[ident] for c in cases]:
            db = task_path / Path(row["env"]["base_db_path"]).name
            require(db.is_file(), "Missing SQL DB")
            row["env"]["base_db_path"] = str(db)
        a, b = [c[ident] for c in cases]
        require(a["env"]["base_db_path"] == b["env"]["base_db_path"], "Different databases")
        for k in (
            "ground_truth_query",
            "expected_sorted",
            "required_unique",
            "no_extra_columns_allowed",
        ):
            require(
                a["problem_statement"].get(k) == b["problem_statement"].get(k), "Different scoring"
            )
        db = Path(a["env"]["base_db_path"])
        sidecars = [task_path / "blocker_registry.json", task_path / "table_descriptions.csv"]
        require(all(p.stat().st_size for p in sidecars), "Incomplete metadata")
        identities[ident] = {
            p.name: hashlib.file_digest(p.open("rb"), "sha256").hexdigest() for p in [db] + sidecars
        }
        query = a["problem_statement"]["ground_truth_query"]
        for row in [a, b]:
            for label, candidate in (
                ("reference", query),
                ("wrong", "SELECT 'comtax-impossible-constant'"),
                ("empty", ""),
            ):
                key, result, ok = grader.evaluate_single_sql_instance(
                    ident, {"model_patch": candidate}, row, task_path
                )
                if not (
                    key == ident and result["completed"] and bool(ok) == (label == "reference")
                ):
                    drift.append([ident, label, result.get("status")])
                else:
                    cnt[label] += 1
        broken = dict(a, env={"base_db_path": str(task_path / "absent.sqlite")})
        _, row, ok = grader.evaluate_single_sql_instance(
            ident, {"model_patch": query}, broken, task_path
        )
        require(not ok and not row["completed"], "Missing DB counted as a model failure")
        cnt["missing_db"] += 1
    return {
        "counts": dict(cnt),
        "pair_count": len(identities),
        "unexpected": drift,
        "files": digest(identities),
        "grader": hashlib.sha256(Path(grader.__file__).read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    result = run(Path(sys.argv[1]), int(sys.argv[2]))
    print(json.dumps(result))
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    require(not result["unexpected"], "SQL preflight failed")
