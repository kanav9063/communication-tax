"""Compute per-task identities inside the corresponding dependency environment."""

import argparse
import contextvars
import json
from pathlib import Path
from unittest.mock import patch

from comtax.identity import car_identity, repo_identity, tau_identity
from comtax.ledger import digest
from comtax.plan import TASKS, episode, read, require

GROUPS = {
    "tau": ["published", "revised", "bank"],
    "sql": ["sql", "hil"],
    "car": ["car"],
    "repo": ["verified", "opening", "dialogue", "pro"],
}


def get(row, root, mock):
    setting = row["setting"]
    if setting in GROUPS["tau"]:
        from loguru import logger

        from comtax.adapters.tau import bind

        logger.remove()
        o, task, _ = bind(row)
        return tau_identity(o, task)
    if setting in GROUPS["car"]:
        from comtax.adapters.car import env, fresh, load, mock_data, scenario_for

        def bind():
            with patch.object(mock_data, "_resolve_data_directory", return_value=str(mock)):
                tasks = load(root, row["split"])
                [idx] = [i for i, t in enumerate(tasks) if t.task_id == row["task"]]
                with patch.object(env, "_load_tasks", return_value=tasks):
                    car = fresh(idx, row["split"])
                return car_identity(car, scenario_for(car.task))

        return contextvars.Context().run(bind)
    if setting in GROUPS["sql"]:
        from comtax.adapters.sql import bind

        return bind(row, root).identity
    from comtax.adapters.swe import inputs

    return repo_identity(inputs(root, row["setting"], row["task"]))


def check(group, root, mock, *, limit=None, compare=True):
    results = {}
    for setting in GROUPS[group]:
        results[setting] = {}
        for t in TASKS[setting][:limit]:
            row = episode(setting, "gemma", "base", t, 1)
            a = get(row, root, mock)
            if compare:
                b = get(episode(setting, "haiku", "cap10-silent", t, 2), root, mock)
                require(
                    a == b,
                    "Condition, seed or provider changed the loaded problem " + setting + "/" + t,
                )
            results[setting][t] = digest(a)
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("group", choices=GROUPS)
    p.add_argument("root", type=Path)
    p.add_argument("--mock", type=Path, help="CAR mock environment directory")
    p.add_argument("--one", action="store_true")
    p.add_argument(
        "--export", type=Path, help="For initial assembly only. Otherwise compare against catalog."
    )
    args = p.parse_args()
    results = check(args.group, args.root, args.mock, limit=1 if args.one else None)
    if args.export:
        with args.export.open("x") as f:
            json.dump(results, f, indent=2, sort_keys=True)
    else:
        ref = read("bindings.json")
        for s, rows in results.items():
            require(rows == {t: ref[s][t] for t in rows}, "Loaded data drift")
    print({"count": sum(map(len, results.values())), "digest": digest(results)})
