"""Immutable input and Python runtime evidence for isolated native workers."""

import argparse
import hashlib
import json
import platform
import sqlite3
from importlib import metadata
from pathlib import Path

from .ledger import digest
from .plan import read, require


def hash_tree(root, pattern="*"):
    root = Path(root).resolve()
    rows = {}
    for file in sorted(root.rglob(pattern)):
        if not file.is_file() or file.suffix in (".pyc", ".pyo") or "__pycache__" in file.parts:
            continue
        require(file.resolve().is_relative_to(root), "Input escapes the pinned directory")
        with file.open("rb") as f:
            rows[file.relative_to(root).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    require(rows, "No files to fingerprint")
    return dict(count=len(rows), digest=digest(rows))


def runtime(names):
    return dict(
        python=platform.python_version(),
        system=platform.system(),
        machine=platform.machine(),
        sqlite=sqlite3.sqlite_version,
        packages={k: metadata.version(k) for k in sorted(names)},
    )


def evidence(group, repo, mock=None):
    if group == "tau":
        return dict(
            native=hash_tree(repo / "src/tau2", "*.py"),
            runtime=runtime(["tau2", "pydantic", "litellm", "rank-bm25"]),
        )
    if group == "car":
        require(mock, "Mock directory required")
        return dict(
            native=hash_tree(repo / "car_bench"),
            mock=hash_tree(mock, "*.jsonl"),
            runtime=runtime(["car-bench", "litellm", "pydantic", "pandas", "jinja2"]),
        )
    if group == "sql":
        folder = repo / "hil_bench"
        files = [
            "ask_human_server.py",
            "templates/problem_full_info.jinja2",
            "utils/calculate_sql_pass_at_1.py",
        ]
        rows = {f: hashlib.sha256((folder / f).read_bytes()).hexdigest() for f in files}
        return dict(
            native=dict(count=len(rows), digest=digest(rows)), runtime=runtime(["pandas", "jinja2"])
        )
    raise ValueError("Unknown environment")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("group", choices=["tau", "car", "sql"])
    p.add_argument("root", type=Path)
    p.add_argument("--mock", type=Path)
    p.add_argument("--record", type=Path, help="Write a candidate for independent review")
    a = p.parse_args()
    r = evidence(a.group, a.root, a.mock)
    if a.record:
        with a.record.open("x") as f:
            json.dump(r, f, sort_keys=True, indent=2)
    else:
        require(
            r == read("checks/environment.json")["workers"][a.group],
            "Code, data or runtime differs from the reference",
        )
    print(json.dumps(r, sort_keys=True))
