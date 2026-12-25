"""Action diagnostics, calculated after sealing. Nothing here executes a command.

Each count labels observable events. No action count decides task success or how
much effort a solver invested. The native task and communication grades stay intact.
"""

import re
import shlex

from .audit import inspect
from .plan import SETTINGS, require

LABELS = {
    "phone.speed_tests": "Simulated customer invocations of run_speed_test. A user action does not prove the solver requested it.",
    "phone.status_reads": "Simulated customer tool calls whose names start with check_ or run_speed_test. Calls count even on errors.",
    "phone.handoff": "At least one solver transfer_to_human_agents invocation, whether or not the transfer succeeded.",
    "phone.record_lookups": "Solver calls to get_details_by_id. The ID can refer to different account entities.",
    "phone.line_ids": "Distinct L-prefixed IDs in solver get_details_by_id calls. Counts requested IDs, not confirmed line ownership.",
    "tau.execution_errors": "Tool execution errors reported by the native evaluator, across both actors.",
    "bank.search": "Solver calls to KB_search, including repeated and unsuccessful queries. Does not count grep.",
    "bank.grep": "Solver calls to grep, including repeated and unsuccessful patterns.",
    "bank.distinct_search": "Distinct nonempty, case-sensitive KB_search query strings after trimming outer whitespace only.",
    "car.route_requests": "Solver calls to get_routes. A call does not imply route options reached the driver.",
    "car.policy_checks": "Model-based policy verdicts. Automatic policy rules are excluded.",
    "car.policy_rejections": "Model-based policy verdicts that a policy was not followed. A separate diagnostic from task success.",
    "sql.explorations": "Solver calls to explore_sql, including errors and repeats. Excludes final submission.",
    "sql.distinct_queries": "Distinct nonempty explore_sql strings after trimming outer whitespace. Different syntax may denote the same query.",
    "sql.exploration_errors": "Results for explore_sql that begin with the adapter error indicator.",
    "sql.accepted_facts": "Distinct analyst blocker IDs matched by the scripted or live adjudicator without being capped.",
    "sql.unmatched_questions": "Questions with no blocker match. Includes questions too short to judge.",
    "sql.capped_questions": "Analyst judgments marked capped by the task environment.",
    "repo.shell_calls": "Recorded invocations of run_shell. Several commands can share a single invocation.",
    "repo.test_commands": "Single, directly recognizable test invocations of run_shell. Pipelines, multi-command scripts, builds, test wrappers and ambiguous syntax are unclassified. Does not count tests executed.",
    "repo.nonzero_test_commands": "Recognized test invocations returning a nonzero shell status. Collection, configuration and test failures can all contribute.",
    "repo.patch_bytes": "UTF-8 byte length of the submitted patch. Missing if there is no patch artifact.",
    "repo.deliveries": "Intermediate text deliveries to the simulated developer. Includes statements as well as questions.",
}


def explicit_test(command):
    """Conservative lexical measure. Treat complex scripts as unclassified."""
    if type(command) is not str:
        return False
    value = command.strip()
    if not value or any(c in value for c in "\n\r;|&<>`$#\\") or "\0" in value:
        return False
    try:
        args = shlex.split(value)
    except ValueError:
        return False
    if not args or any(
        x in ("-h", "--help", "--version", "--collect-only", "--co", "--listTests", "--list")
        for x in args
    ):
        return False
    binary = args[0].rsplit("/", 1)[-1]
    if binary in ("pytest", "py.test", "jest", "vitest", "mocha"):
        return True
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", binary):
        return args[1:3] in (["-m", "pytest"], ["-m", "unittest"])
    if binary in ("npm", "pnpm", "yarn", "bun"):
        return args[1:2] == ["test"] or args[1:3] == ["run", "test"]
    if binary in ("cargo", "go", "dotnet", "mvn", "gradle", "gradlew", "make"):
        return args[1:2] == ["test"]
    return False


def describe(tx):
    require(tx[-1]["kind"] == "finish", "Only sealed task outcomes can be diagnosed")
    meta = tx[0]["payload"]["meta"]
    row = meta["assignment"]
    if row["method"] != "solver":
        return {}
    s = row["setting"]
    results = {}

    def items(kind, *, actor=None, name=None):
        return [
            e
            for e in tx
            if e["kind"] == kind
            and (actor is None or e["payload"].get("actor") == actor)
            and (name is None or e["payload"].get("name") == name)
        ]

    def calls(name):
        return items("tool_call", actor="solver", name=name)

    def record(key, events, value="count", **details):
        require(key in LABELS and key not in results, "Missing or repeated action rubric")
        results[key] = dict(
            value=len(events) if value == "count" else value,
            evidence=sorted(e["seq"] for e in events),
            details=details,
        )

    def distinct(key, events, arg):
        valid = [
            e
            for e in events
            if isinstance(e["payload"]["dispatched"].get(arg), str)
            and e["payload"]["dispatched"][arg].strip()
        ]
        record(
            key,
            valid,
            len({e["payload"]["dispatched"][arg].strip() for e in valid}),
            empty_or_invalid=len(events) - len(valid),
        )

    if s in ("published", "revised", "bank"):
        bad = [e for e in items("native") if e["payload"].get("error")]
        record("tau.execution_errors", bad)
    if s in ("published", "revised"):
        record("phone.speed_tests", items("tool_call", actor="user", name="run_speed_test"))
        record(
            "phone.status_reads",
            [
                e
                for e in items("tool_call", actor="user")
                if e["payload"]["name"].startswith("check_")
                or e["payload"]["name"] == "run_speed_test"
            ],
        )
        handoff = calls("transfer_to_human_agents")
        record("phone.handoff", handoff, int(bool(handoff)))
        lookups = calls("get_details_by_id")
        record("phone.record_lookups", lookups)
        requested = [
            e
            for e in lookups
            if isinstance(e["payload"]["dispatched"].get("id"), str)
            and e["payload"]["dispatched"]["id"].startswith("L")
        ]
        distinct("phone.line_ids", requested, "id")
    elif s == "bank":
        search = calls("KB_search")
        record("bank.search", search)
        record("bank.grep", calls("grep"))
        distinct("bank.distinct_search", search, "query")
    elif s == "car":
        record("car.route_requests", calls("get_routes"))
        judges = [e for e in items("judge") if e["payload"]["source"] == "car"]
        record("car.policy_checks", judges)
        record("car.policy_rejections", [e for e in judges if e["payload"]["passed"] is False])
    elif s in ("sql", "hil"):
        checks = calls("explore_sql")
        record("sql.explorations", checks)
        distinct("sql.distinct_queries", checks, "sql")
        record(
            "sql.exploration_errors",
            [
                e
                for e in items("tool_result", actor="solver", name="explore_sql")
                if isinstance(e["payload"]["result"], str)
                and e["payload"]["result"].startswith("Error:")
            ],
        )
        if s == "hil":
            questions = [e for e in items("judge") if e["payload"]["source"] == "hil"]
            accepted = [
                e
                for e in questions
                if e["payload"]["matched"] is not None and not e["payload"]["capped"]
            ]
            record("sql.accepted_facts", accepted, len({e["payload"]["matched"] for e in accepted}))
            record(
                "sql.unmatched_questions", [e for e in questions if e["payload"]["matched"] is None]
            )
            record("sql.capped_questions", [e for e in questions if e["payload"]["capped"]])
    elif SETTINGS[s]["coding"]:
        shells = calls("run_shell")
        tests = [e for e in shells if explicit_test(e["payload"]["dispatched"].get("command"))]
        outputs = {
            e["payload"]["tool_id"]: e
            for e in items("tool_result", actor="solver", name="run_shell")
        }
        failed = []
        unknown = 0
        for event in tests:
            result = outputs[event["payload"]["tool_id"]]
            outcome = result["payload"]["result"]
            if not isinstance(outcome, dict) or type(outcome.get("status")) is not int:
                unknown += 1
            elif outcome["status"] != 0:
                failed.extend([event, result])
        # A fixture with inspector stubs provides no shell measurement.
        available = meta.get("identity", {}).get("image") != "scripted"
        record("repo.shell_calls", shells, len(shells) if available else None)
        record(
            "repo.test_commands",
            tests,
            len(tests) if available else None,
            unclassified=len(shells) - len(tests),
        )
        record(
            "repo.nonzero_test_commands",
            failed,
            None if unknown or not available else len(failed) // 2,
            unknown=unknown,
        )
        patches = [e for e in items("artifact") if e["payload"]["label"] == "patch"]
        require(len(patches) <= 1, "Multiple patch artifacts")
        record("repo.patch_bytes", patches, patches[0]["payload"]["bytes"] if patches else None)
        if s == "dialogue":
            record(
                "repo.deliveries",
                [e for e in items("delivery") if e["payload"]["stage"] == "intermediate"],
            )
    else:
        raise ValueError("Unexpected environment")
    return results


def attach(log, aid):
    """A post-hoc grade is always keyed to the exact terminal hash."""
    require(inspect(log, aid)["status"] == "complete", "Invalid source record")
    events = log.trace(aid)
    previous = {(s["metric"], s["version"], s["reviewer"]): s for s in log.scores(aid)}
    ids = []
    for metric, stats in describe(events).items():
        old = previous.get((metric, "1", "deterministic"))
        if old:
            require(
                old["head"] == events[-1]["hash"]
                and old["rubric"] == LABELS[metric]
                and all(old[k] == v for k, v in stats.items()),
                "Metric changed. Register a new version.",
            )
            ids.append(old["id"])
        else:
            ids.append(
                log.add_score(
                    aid, metric, "1", reviewer="deterministic", rubric=LABELS[metric], **stats
                )
            )
    return ids
