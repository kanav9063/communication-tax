"""A common interaction layer for full, incomplete and two-way repository repair.

No host shell or Docker socket. The caller supplies a clean, network-free
workspace and a separate evaluator. The fixture implementation in verify_repo_flow
has no real checkout and cannot enter the study lane.
"""

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from ..identity import pin, repo_identity
from ..ledger import digest
from ..plan import TASKS, C, read, require
from ..pro import check_status
from ..protocol import grade_tests, issue_view, lock
from ..routing import Session

DIALOGUE_TEMPLATE = "368ef1c8cf911e79078ebefacaea67ddfad50fd79fbd7ac8a2988c6828b11447"
SYSTEM = (
    "Resolve the issue in the supplied repository. You can inspect files, make changes and run tests. "
    "The repository diff is your submission. Use finish_work alone when you are ready to submit. "
    "Do not include the patch in a user message."
)
AVAILABLE = " You can send a message to the user and continue working after their response."
UNATTENDED = " No user is available. A message ends the task and submits the current diff."
FINISH = dict(
    name="finish_work",
    description="Seal the current diff and return control. Call alone.",
    parameters={"type": "object", "properties": {}},
)


class Workspace(Protocol):
    """No evaluation data or simulator state may enter the work container."""

    def identity(self) -> dict: ...
    def tools(self) -> list: ...
    def apply(self, name: str, args: dict): ...
    def seal(self) -> str: ...


class Evaluator(Protocol):
    def evaluate(self, setting: str, task: str, patch: str) -> dict: ...


@lru_cache(maxsize=3)
def corpus(root, name):
    import polars as pl

    path = Path(root) / (name + ".parquet")
    pinned = read("source-receipt.json")["inputs"][path.name]
    require(hashlib.sha256(path.read_bytes()).hexdigest() == pinned, "Dataset digest changed")
    entries = pl.read_parquet(path).to_dicts()
    require(
        len(entries) == len(set(v["instance_id"] for v in entries)) == 500,
        "Unexpected dataset size",
    )
    return {t["instance_id"]: t for t in entries}


@lru_cache(maxsize=1)
def pro_manifest():
    lines = (C / "pro-v2.sha256").read_text().splitlines()
    refs = {rel: h for h, rel in (v.split("  ", 1) for v in lines)}
    require(
        len(lines) == len(refs) == 511
        and digest(refs)
        == read("source-receipt.json")["inputs"]["pro-v2/selected_release_checksums"],
        "Pro V2 manifest drift",
    )
    return refs


def pro_task(folder, task):
    require(task in TASKS["pro"], "Unscheduled Pro task")
    prefix = "tasks/" + task + "/"
    paths = {name: h for name, h in pro_manifest().items() if name.startswith(prefix)}
    require(len(paths) == 10, "Incomplete Pro manifest")
    for name, h in paths.items():
        path = Path(folder) / name
        require(
            path.resolve().is_relative_to(Path(folder).resolve())
            and not path.is_symlink()
            and hashlib.sha256(path.read_bytes()).hexdigest() == h,
            "Pro V2 file mismatch",
        )
    view = (Path(folder) / prefix / "instruction.md").read_bytes().decode()
    require(view.strip(), "Empty task")
    return view, digest(paths)


def dialogue_prompt(template, repo, hidden):
    from jinja2 import Environment, StrictUndefined

    raw = Path(template).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == DIALOGUE_TEMPLATE, "Dialogue user template changed")
    return (
        Environment(undefined=StrictUndefined)
        .from_string(raw.decode())
        .render(
            persona=hidden["persona"], repo=repo, full_problem_statement=hidden["specification"]
        )
    )


def inputs(root, setting, task):
    require(
        setting in ("verified", "opening", "dialogue", "pro") and task in TASKS[setting],
        "Invalid repository",
    )
    if setting == "pro":
        issue, source = pro_task(Path(root) / "pro-snapshot", task)
        return issue, None, source
    name = "verified" if setting == "verified" else "dialogue"
    data = corpus(root, name)[task]
    views = issue_view(setting, data)
    actor = None
    if setting == "dialogue":
        actor = dialogue_prompt(
            Path(root) / "dialogue-templates/user_system_template.txt",
            data["repo"],
            views["simulator_only"],
        )
    return views["solver_opening"], actor, digest(lock()[task])


def check_grade(setting, task, report, patch, identity):
    require(
        type(report) is dict and report["task"] == task and report["patch"] == digest(patch),
        "Score for another patch",
    )
    require(
        report["image"] == identity["image"]
        and report["base"] == identity["base"]
        and report["fresh"] is True
        and report["environment_ok"] is True,
        "Fresh offline evaluation not established",
    )
    require(
        report.get("stdout") is not None and report.get("stderr") is not None,
        "Missing evaluator output",
    )
    if "workspace" in identity:
        require(
            report.get("evaluator") and report["evaluator"] != identity["workspace"],
            "Grade requires a fresh evaluation container",
        )
    if "qualification" in identity:
        require(
            report.get("qualification") == identity["qualification"]
            and report.get("control") is False,
            "Missing or wrong image qualification",
        )
    if report.get("no_submission"):
        require(
            patch == ""
            and report.get("applied") is False
            and report.get("completed") is False
            and report["reward"] == 0
            and report.get("control") is False,
            "A blank submission must have no execution and no success",
        )
        return 0, {"pass": False, "reason": "empty_patch", "executed": False}
    require(patch and report.get("control", False) is False, "A control cannot supply a grade")
    if setting == "pro":
        require(
            report["source"] == identity["source"] and report["completed"] is True,
            "Invalid Pro grader",
        )
        require(type(report["reward"]) is int and report["reward"] in (0, 1), "Invalid reward")
        require(
            isinstance(report["test_report"], dict) and report["test_report"],
            "Missing native test results",
        )
        require(digest(report["config"]) == identity["config"], "Different Pro test selection")
        checked = check_status(report["config"], report["test_report"])
        require(
            report["reward"] == int(checked["pass"]), "Native and independent Pro status disagree"
        )
        return report["reward"], checked
    require(report["test_patch"] == lock()[task]["test_patch"], "Test patch changed")
    result = grade_tests(
        task,
        report["official"],
        report["outcomes"],
        clean_checkout=report["fresh"],
        base=report["base"],
        applied=report["applied"],
        completed=report["completed"],
    )
    require(
        type(report["reward"]) is int and int(result["pass"]) == report["reward"],
        "Native and independent test status disagree",
    )
    return report["reward"], result


def run(
    log,
    row,
    transport,
    metadata,
    *,
    workspace,
    evaluator,
    root,
    lane="fixture",
    attempt=1,
    steps=100,
):
    setting, task = row["setting"], row["task"]
    if lane != "fixture":
        require(
            not getattr(workspace, "scripted", True) and not getattr(evaluator, "scripted", True),
            "A mocked repository cannot supply a benchmark score",
        )
    try:
        opening, driver, source = inputs(root, setting, task)
        frozen = pin(row, repo_identity((opening, driver, source)))
        identity = workspace.identity()
        if lane != "fixture":
            require(
                identity.get("qualification")
                and identity.get("workspace")
                and metadata.get("image_digest") == identity.get("image")
                and not getattr(workspace, "scripted", True),
                "Workspace does not match a qualified image and release",
            )
        require(
            identity["task"] == task and identity["clean"] is True and identity["source"] == source,
            "Wrong repository or initial state",
        )
        require(
            identity["offline"] is True and identity["image"] and identity["base"],
            "Missing base, image or offline evidence",
        )
        if setting != "pro":
            require(
                identity["base"] == lock()[task]["base"]
                and identity["setup"] == lock()[task]["setup"],
                "Wrong checkout or environment",
            )
        else:
            cfg = Path(root) / "pro-snapshot/tasks" / task / "tests/config.json"
            require(
                identity["config"] == digest(json.loads(cfg.read_bytes())), "Pro evaluator drift"
            )
        tools = workspace.tools() + [FINISH]
        require(len(set(t["name"] for t in tools)) == len(tools), "Conflicting workspace tool name")
    except Exception as exc:
        with Session(log, row, transport, "", metadata, lane=lane, attempt=attempt) as s:
            s.fail("setup", type(exc).__name__, message=str(exc))
        raise
    meta = dict(
        metadata,
        loaded=frozen,
        adapter="repo/1",
        identity=identity,
        step_limit=steps,
        tool_schema=digest(tools),
        user_system=digest(driver) if driver else None,
    )
    with Session(
        log,
        row,
        transport,
        SYSTEM + (AVAILABLE if driver else UNATTENDED),
        meta,
        lane=lane,
        attempt=attempt,
    ) as s:
        s.user(opening)
        sealed = []
        observe = getattr(workspace, "observe_checkout", None)

        def submit_patch():
            if observe:
                s.emit("diagnostic", source="checkout_final", files=observe())
            sealed.append(workspace.seal())

        def execute(name, args):
            if name == "finish_work":
                if batch != 1 or args:
                    return "Error: call finish_work alone, without arguments."
                submit_patch()
                return "Submission recorded. Give the user a final message."
            if name not in {t["name"] for t in tools}:
                return "Error: unknown workspace action"
            before = len(getattr(workspace, "extras", ()))
            files = observe() if observe else None
            response = workspace.apply(name, args)
            if observe:
                s.emit(
                    "diagnostic", source="checkout_change", step=step, before=files, after=observe()
                )
            for idx, extra in enumerate(getattr(workspace, "extras", ())[before:], start=before):
                reference = log.artifact(
                    s.aid, "shell_output_" + str(idx), extra, "application/json"
                )
                s.emit(
                    "diagnostic",
                    source="checkout",
                    truncated_for_context=True,
                    step=step,
                    full_output=reference,
                )
            return response

        reason = "turn_limit"
        for step in range(steps):
            res = s.solve([] if sealed else tools)
            if res.tools:
                batch = len(res.tools)
                s.act(res, execute)
                continue
            if sealed or not driver:
                if not sealed:
                    submit_patch()
                s.deliver("exit", res.text, kind="exit")
                reason = "final"
                break
            s.deliver("reply/" + str(step), res.text)
            s.user(s.simulate(driver).text)
        if not sealed:
            submit_patch()
        [patch] = sealed
        fingerprint = s.submit("patch", patch)
        try:
            report = evaluator.evaluate(setting, task, patch)
        except Exception:
            partial = getattr(evaluator, "partial", None)
            if partial:
                log.artifact(
                    s.aid,
                    "incomplete_evaluation",
                    json.dumps(partial, ensure_ascii=False, allow_nan=False),
                    "application/json",
                )
            raise
        artifact = log.artifact(
            s.aid,
            "grade_report",
            json.dumps(report, ensure_ascii=False, allow_nan=False),
            "application/json",
        )
        score, components = check_grade(setting, task, report, patch, identity)
        native = (
            "scripted status maps"
            if lane == "fixture"
            else ("SWE-bench Pro V2" if setting == "pro" else "SWE-bench Verified")
        )
        s.grade(
            score,
            native=native,
            details=dict(submission=fingerprint, report=artifact, tests=components),
            reason=reason,
        )
        return s.aid
