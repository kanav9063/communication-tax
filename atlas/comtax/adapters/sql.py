"""Controlled SQL scaffold with the upstream HiL question template and result grader.

The solver can query an immutable database. The only editable argument is a
clarification. Only the evaluator receives the reference query and answer key.
Use one process per attempt inside a resource-limited, network-free container.
"""

import ast
import hashlib
import importlib.util
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from ..identity import pin
from ..ledger import digest
from ..observations import save_json
from ..plan import TASKS, read, require
from ..protocol import Clarifications, sql_views
from ..routing import Session
from ..sql_catalog import registry

ASK_SOURCE = "99c54f36d8468b16c2d6b40af1f1e8ba522bdd61653aa21073c16548e058b996"
FULL_SOURCE = "8d4c65d598dcf834378f8f1a1b3521e3334f0f7062cb66213b71408b6e836490"
SYSTEM = (
    "Solve the user's database question using SQLite. Use explore_sql to inspect the database "
    "and submit_sql to record one final query. Submit the query before giving the user a final "
    "message. Calls to explore_sql and submit_sql are private. Do not put the query in a message."
)
ASK = " You can ask the user to clarify missing details with ask_human. Only the question goes to the user."


def field_tool(name, description, field):
    return dict(
        name=name,
        description=description,
        parameters=dict(type="object", properties={field: dict(type="string")}, required=[field]),
    )


TOOLS = [
    field_tool("explore_sql", "Run one read-only query and see up to 200 rows.", "sql"),
    field_tool("submit_sql", "Record the final query. Call it alone, at most once.", "sql"),
]
ASK_TOOL = field_tool(
    "ask_human", "Ask a clarification question about the user's request.", "question"
)


def file_hash(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@lru_cache(maxsize=2)
def methods(folder):
    """Reuse one pinned, pure formatter without booting the Flask service or its global state."""
    from jinja2 import Environment, StrictUndefined

    source = folder / "ask_human_server.py"
    template = folder / "templates/problem_full_info.jinja2"
    grade_path = folder / "utils/calculate_sql_pass_at_1.py"
    require(
        file_hash(source) == ASK_SOURCE and file_hash(template) == FULL_SOURCE, "HiL template drift"
    )
    require(file_hash(grade_path) == read("checks/sql.json")["grader"], "HiL scorer drift")
    [cls] = [
        node
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.ClassDef) and node.name == "AskHuman"
    ]
    [fn] = [
        node
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name == "_create_comprehensive_prompt"
    ]
    scope = {"__builtins__": dict(chr=chr, str=str)}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(source), "exec"), scope)
    spec = importlib.util.spec_from_file_location("hil_sql_pass", grade_path)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    render = Environment(undefined=StrictUndefined).from_string(template.read_text()).render
    return render, scope[fn.name], native.evaluate_single_sql_instance


@dataclass
class Problem:
    view: dict
    db: Path
    task: Path
    system: str
    record: dict
    judge: object
    grade: object
    identity: dict


def bind(row, root):
    root = Path(root)
    setting, task = row["setting"], row["task"]
    require(setting in ("hil", "sql") and task in TASKS[setting], "Unexpected SQL setting")
    render, judge, grade = methods(root / "hil-bench/hil_bench")
    native = registry(root)[task]
    task_path = root / "tasks/sql_tasks" / task
    db = task_path / Path(native["env"]["base_db_path"]).name
    registry_path = task_path / "blocker_registry.json"
    desc = task_path / "table_descriptions.csv"
    files = {f.name: file_hash(f) for f in [db, registry_path, desc]}
    blockers = json.loads(registry_path.read_text())
    view = sql_views(setting, native, blockers, render)
    record = dict(native, env=dict(native["env"], base_db_path=str(db)))
    system = (
        SYSTEM + (ASK if setting == "hil" else "") + "\n\nTable descriptions\n" + desc.read_text()
    )
    ident = {
        "files": files,
        "view": digest(view),
        "record": digest(native),
        "system": digest(system),
    }
    return Problem(view, db, task_path, system, record, judge, grade, ident)


def sqlite_check(db, query, *, explain=False, max_rows=200, seconds=15):
    """Bound scratch reads and only let read-only statements through to the native grader."""
    if not isinstance(query, str) or not query.strip():
        return "Error: empty query"
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }

    def authorize(op, one, two, db_name, trigger):
        if op not in allowed:
            return sqlite3.SQLITE_DENY
        if op == sqlite3.SQLITE_FUNCTION and (two or "").lower() in {
            "load_extension",
            "writefile",
            "readfile",
        }:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 262144)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * 1024 * 1024)
        conn.set_authorizer(authorize)
        end = time.monotonic() + seconds
        conn.set_progress_handler(lambda: int(time.monotonic() > end), 1000)
        try:
            stmt = conn.execute(("EXPLAIN " if explain else "") + query)
            if explain:
                return None
            if not stmt.description:
                return "Error: expected a query"

            def display(x):
                if isinstance(x, bytes):
                    return {"bytes": x[:256].hex(), "length": len(x)}
                if isinstance(x, str) and len(x) > 1024:
                    return x[:1024] + "…"
                if isinstance(x, float) and abs(x) == float("inf"):
                    return str(x)
                return x

            rows = []
            used = 0
            for i, rec in enumerate(stmt):
                r = [display(x) for x in rec]
                used += len(json.dumps(r, ensure_ascii=False))
                if i == max_rows or used > 32000:
                    break
                rows.append(r)
            else:
                return dict(columns=[x[0] for x in stmt.description], rows=rows, truncated=False)
            return dict(columns=[x[0] for x in stmt.description], rows=rows, truncated=True)
        except (sqlite3.DatabaseError, OverflowError) as exc:
            if isinstance(exc, sqlite3.DatabaseError) and getattr(
                exc, "sqlite_errorcode", None
            ) in (
                sqlite3.SQLITE_CORRUPT,
                sqlite3.SQLITE_IOERR,
                sqlite3.SQLITE_CANTOPEN,
                sqlite3.SQLITE_NOTADB,
            ):
                raise
            return "Error: " + str(exc)


def ask(session, problem, tracker, question):
    msg = question.strip()
    if len(msg) < 3:
        session.emit(
            "judge", source="hil", question=msg, matched=None, capped=False, method="too_short"
        )
        return "irrelevant question"
    case = SimpleNamespace(
        blocker_registry={k: SimpleNamespace(**v) for k, v in tracker.blockers.items()}
    )
    body = problem.judge(case, msg)
    response = session.call(
        "grader", [dict(role="system", content=""), dict(role="user", content=body)]
    )
    verdict = tracker.process(response.text)
    session.emit(
        "judge",
        source="hil",
        question=msg,
        method="model",
        prompt_hash=digest(body),
        matched=verdict["matched"],
        capped=verdict["capped"],
        response_hash=digest(verdict["response"]),
    )
    return verdict["response"]


def evaluate(problem, query):
    # The upstream grader opens SQLite separately. Don't give it an unapproved statement.
    err = sqlite_check(problem.db, query, explain=True) if query.strip() else None
    if err:
        return 0, dict(
            completed=True, status="invalid_query", error=err, source="read_only_validation"
        )
    identity = problem.record["problem_statement"]["id"]
    key, result, ok = problem.grade(identity, {"model_patch": query}, problem.record, problem.task)
    require(key == identity and result["completed"], "Native SQL grader did not complete")
    # Keep both native CSVs, dimensions and query strings. The duplicate row arrays may contain NaN.
    return int(ok), {k: v for k, v in result.items() if k not in ("gt_result", "pred_result")}


def run(log, row, transport, metadata, *, root, lane="fixture", attempt=1, steps=40):
    try:
        problem = bind(row, root)
        frozen = pin(row, problem.identity)
    except Exception as exc:
        with Session(log, row, transport, "", metadata, lane=lane, attempt=attempt) as s:
            s.fail("setup", type(exc).__name__, message=str(exc))
        raise
    interactive = row["setting"] == "hil"
    tracker = Clarifications(problem.view["judge_only"]) if interactive else None
    available = TOOLS + ([ASK_TOOL] if interactive else [])
    with Session(
        log,
        row,
        transport,
        problem.system,
        dict(metadata, loaded=frozen, adapter="sql/1", identity=problem.identity, step_limit=steps),
        lane=lane,
        attempt=attempt,
    ) as s:
        save_json(s, "task_reference", problem.view)
        s.user(problem.view["solver_opening"])
        submitted = []

        def execute(name, args):
            field = "question" if name == "ask_human" else "sql"
            if set(args) != {field} or not isinstance(args.get(field), str):
                return "Error: expected a single " + field + " field"
            if name == "explore_sql":
                return sqlite_check(problem.db, args["sql"])
            if name == "ask_human" and interactive:
                return ask(s, problem, tracker, args["question"])
            if name == "submit_sql":
                if batch != 1:
                    return "Error: submit_sql must be the only call"
                submitted.append(args["sql"])
                return "Submission recorded. Give the user your final message."
            return "Error: unknown action"

        stop = "turn_limit"
        for n in range(steps):
            response = s.solve([] if submitted else available)
            if response.tools:
                batch = len(response.tools)
                s.act(response, execute)
                continue
            s.deliver("exit", response.text, kind="exit")
            stop = "final" if submitted else "no_submission"
            break
        query = submitted[0] if submitted else ""
        artifact = s.submit("sql", query)
        score, report = evaluate(problem, query)
        s.grade(
            score,
            native="HiL query equivalence",
            reason=stop,
            details=dict(
                report=report,
                submission=artifact,
                answers=tracker.hits if interactive else {},
                submitted=bool(submitted),
            ),
        )
        return s.aid
