"""Verified evaluator adapter. Load only the offline Python test commands and scorer.

This module belongs in the separate evaluator process. Never mount it, its full
problem records or grading artifacts in the working checkout presented to a solver.
"""

import ast
import hashlib
import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace

from .adapters.swe import corpus
from .ledger import digest
from .plan import require
from .protocol import grade_tests, lock

PIN = "ed8bac69374c2df081fc290aa205115df8f9768a46888cce48eac8027ee918f6"


def selected(path, names, scope):
    """Restrict imports to pure functions in the pinned release. No dataset or image downloads."""
    parts = [
        n
        for n in ast.parse(path.read_text()).body
        if isinstance(n, ast.FunctionDef) and n.name in names
    ]
    require(
        set(n.name for n in parts) == set(names) and len(parts) == len(names),
        "Incomplete upstream sources",
    )
    exec(compile(ast.Module(body=parts, type_ignores=[]), path.name, "exec"), scope)
    return scope


@lru_cache(maxsize=1)
def upstream(root):
    from unidiff import PatchSet

    folder = Path(root) / "swebench" / "harness"
    files = {
        str(f.relative_to(folder)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in folder.rglob("*.py")
        if f.relative_to(folder).parts[0]
        in ["constants", "log_parsers", "utils.py", "grading.py", "test_spec"]
    }
    require(len(files) == 26 and digest(files) == PIN, "SWE-bench harness changed")
    require(
        not any(k == "swebench" or k.startswith("swebench.") for k in sys.modules),
        "Use a separate clean process for the Verified grader",
    )
    for name, path in [("swebench", folder.parent), ("swebench.harness", folder)]:
        pkg = ModuleType(name)
        pkg.__path__ = [str(path)]
        sys.modules[name] = pkg
    # Only type annotations refer to TestSpec. The log parser consumes repo and version.
    spec = ModuleType("swebench.harness.test_spec.test_spec")
    spec.TestSpec = SimpleNamespace
    sys.modules[spec.__name__] = spec
    util = ModuleType("swebench.harness.utils")
    util.__dict__.update(re=re, PatchSet=PatchSet)
    selected(folder / "utils.py", ["get_modified_files", "ansi_escape"], util.__dict__)
    sys.modules[util.__name__] = util
    import swebench.harness.constants as const
    import swebench.harness.grading as grading

    scope = selected(
        folder / "test_spec" / "python.py",
        ["get_test_directives", "make_eval_script_list_py"],
        dict(
            re=re,
            get_modified_files=util.get_modified_files,
            **{
                k: getattr(const, k)
                for k in (
                    "SWEbenchInstance",
                    "NON_TEST_EXTS",
                    "MAP_REPO_VERSION_TO_SPECS",
                    "START_TEST_OUTPUT",
                    "END_TEST_OUTPUT",
                )
            },
        ),
    )
    return grading, const, scope["make_eval_script_list_py"]


def descriptor(root, task):
    ref = lock()[task]
    row = corpus(root, "verified")[task]
    tests = {k: json.loads(row[k]) for k in ("FAIL_TO_PASS", "PASS_TO_PASS")}
    require(
        row["base_commit"] == ref["base"]
        and row["repo"] == ref["repo"]
        and digest(row["test_patch"]) == ref["test_patch"]
        and digest(tests) == ref["tests"],
        "Wrong grading inputs",
    )
    spec = SimpleNamespace(repo=row["repo"], version=row["version"], instance_id=task)
    return row, spec, tests


def commands(root, task):
    _, c, make = upstream(root)
    row, obj, _ = descriptor(root, task)
    lines = make(
        row,
        c.MAP_REPO_VERSION_TO_SPECS[obj.repo][obj.version],
        "testbed",
        "/testbed",
        row["base_commit"],
        row["test_patch"],
    )
    require(
        lines.count(": '" + c.START_TEST_OUTPUT + "'")
        == lines.count(": '" + c.END_TEST_OUTPUT + "'")
        == 1,
        "Unexpected evaluator boundaries",
    )
    return "\n".join(["#!/bin/bash", "set -uxo pipefail"] + lines) + "\n"


def parse(root, task, text):
    g, c, _ = upstream(root)
    row, spec, official = descriptor(root, task)
    require(
        text.count(c.START_TEST_OUTPUT) == text.count(c.END_TEST_OUTPUT) == 1
        and text.index(c.START_TEST_OUTPUT) < text.index(c.END_TEST_OUTPUT),
        "Missing or ambiguous test boundary",
    )
    inner = text.split(c.START_TEST_OUTPUT, 1)[1].split(c.END_TEST_OUTPUT, 1)[0]
    # The upstream parser may use the entire log when a bracket is empty.
    # A solved instance must be supported by test output inside the markers.
    inner_status = g.MAP_REPO_TO_PARSER[spec.repo](inner, spec)
    with TemporaryDirectory() as d:
        f = Path(d) / "log.txt"
        f.write_text(text, encoding="utf8")
        status, ok = g.get_logs_eval(spec, str(f))
    require(ok and status and status == inner_status, "The native log is incomplete")
    check = grade_tests(
        task,
        official,
        status,
        clean_checkout=True,
        applied=True,
        completed=True,
        base=row["base_commit"],
    )
    native = g.get_resolution_status(g.get_eval_tests_report(status, official))
    require(
        check["pass"] == (native == g.ResolvedStatus.FULL.value),
        "Native and independent verdicts differ",
    )
    return dict(official=official, outcomes=status, reward=int(check["pass"]), components=check)
