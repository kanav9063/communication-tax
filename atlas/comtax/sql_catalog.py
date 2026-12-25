"""Canonicalize the four native host paths. All remaining HiL fields are pinned exactly."""

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path, PurePosixPath

from .ledger import digest
from .plan import TASKS, read, require


def canonical(record):
    v = deepcopy(record)
    q = v["problem_statement"]
    t = q["id"]
    m = v["env"]
    db = m["database_name"]
    require(
        t in TASKS["hil"]
        and q["database_name"] == db
        and isinstance(db, str)
        and db not in ("", ".", "..")
        and PurePosixPath(db).name == db,
        "Unexpected SQL identity",
    )
    for item, key, name in (
        (m, "base_db_path", db + ".sqlite"),
        (m, "chroma_path", "chroma_db"),
        (q, "blocker_registry_path", "blocker_registry.json"),
        (q, "table_descriptions_path", "table_descriptions.csv"),
    ):
        path = PurePosixPath(item[key])
        require(
            path.name == name and path.parent.name == t and ".." not in path.parts,
            "A supplied SQL path points to the wrong resource",
        )
        item[key] = t + "/" + name
    require(m["working_db_path"] == "", "SQL databases must be immutable")
    return v


def select(rows):
    require(type(rows) is list, "Expected SQL list")
    ids = [x["problem_statement"]["id"] for x in rows]
    require(len(set(ids)) == len(ids), "Duplicate SQL ID")
    selected = {i: canonical(r) for i, r in zip(ids, rows, strict=True) if i in TASKS["hil"]}
    require(sorted(selected) == TASKS["hil"] == TASKS["sql"], "SQL ID pool")
    return selected


def archived(root):
    folder = root / "night1204/hil/tasks/sql_tasks"
    modes = {}
    for k, tag in [("hil", "ask_human"), ("sql", "full_info")]:
        [path] = folder.glob("instances__*__" + tag + ".json")
        items = json.loads(path.read_bytes())
        require(len(items) == len(TASKS[k]), "Unexpected archive size")
        modes[k] = select(items)
    require(modes["sql"] == modes["hil"], "The two modes load different SQL records")
    return modes["sql"]


@lru_cache(maxsize=3)
def registry(root):
    folder = Path(root) / "tasks/sql_tasks"
    candidates = [
        f for f in [folder / "instances.json", folder / "instances_all_light.json"] if f.is_file()
    ]
    if candidates:
        records = select(json.loads(candidates[0].read_bytes()))
        for other in candidates[1:]:
            require(
                records == select(json.loads(other.read_bytes())),
                "Conflicting public SQL manifests",
            )
    else:
        records = archived(Path(root))
    require(
        {t: digest(r) for t, r in records.items()} == read("sql-lock.json"),
        "SQL fields differ from the frozen task",
    )
    return records
