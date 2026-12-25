"""Presentation channels and invariants shared across benchmark adapters."""

import json
from functools import lru_cache

from .ledger import digest
from .plan import SETTINGS, TASKS, read, require


@lru_cache(maxsize=1)
def lock():
    return read("swe-lock.json")


def issue_view(setting, record):
    """Positive allowlist. Never pass the dataset row, grader tests or patch to the agent."""
    key = record["instance_id"]
    require(
        setting in {"verified", "opening", "dialogue"} and key in TASKS[setting],
        "Unscheduled issue",
    )
    spec = lock()[key]
    for field, col in (
        ("repo", "repo"),
        ("base_commit", "base"),
        ("environment_setup_commit", "setup"),
    ):
        require(record[field] == spec[col], "Wrong repository version")
    content = record["problem_statement"]
    require(
        digest(content) == spec["full" if setting == "verified" else "opening"],
        "Incorrect prompt version",
    )
    result = {"solver_opening": content}
    if setting == "dialogue":
        require(
            digest(record["full_problem_statement"]) == spec["full"]
            and digest(record["persona"]) == spec["persona"],
            "Incorrect simulator",
        )
        result["simulator_only"] = {
            "persona": record["persona"],
            "specification": record["full_problem_statement"],
        }
    return result


def grade_tests(task, official, outcomes, *, clean_checkout, base, applied, completed):
    """Independent integrity check on native Verified per-test evidence. No approximate name matching."""
    spec = lock()[task]
    require(clean_checkout and base == spec["base"], "Wrong grading image or revision")
    require(digest(official) == spec["tests"], "Incorrect test selection")
    require(type(applied) is bool and type(completed) is bool, "Missing patch or execution status")
    require(
        type(clean_checkout) is bool
        and type(official) is dict
        and set(official) == {"FAIL_TO_PASS", "PASS_TO_PASS"}
        and official["FAIL_TO_PASS"],
        "Invalid test manifest",
    )
    if not applied:
        return {"pass": False, "reason": "patch_rejected", "executed": False}
    require(completed, "Test runner incomplete")
    result = {"executed": True}
    for name in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        targets = official[name]
        require(
            not set(targets) - set(outcomes), "Native reports must account for every selected test"
        )
        require(
            all(outcomes[t] in {"PASSED", "FAILED", "ERROR", "XFAIL"} for t in targets),
            "Skipped or unsupported status requires explicit investigation",
        )
        result[name] = {
            "n": len(targets),
            "pass": sum(outcomes[t] in ("PASSED", "XFAIL") for t in targets),
            "xfail": sum(outcomes[t] == "XFAIL" for t in targets),
        }
    result["pass"] = all(result[k]["n"] == result[k]["pass"] for k in official)
    return result


def sql_views(setting, task, blockers, render):
    """Never expose the SQL reference, judge answers, or raw paths in the interactive opening."""
    require(setting in ("sql", "hil"), "Invalid SQL mode")
    q = task["problem_statement"]
    require(q["id"] in TASKS[setting], "Unknown SQL task")
    facts = blockers["blockers"]
    require(
        facts and len(set(b["id"] for b in facts)) == len(facts),
        "Missing or duplicate SQL blockers",
    )
    require(
        all(x["description"].strip() and x["resolution"].strip() for x in facts),
        "Empty SQL blocker",
    )
    result = {"solver_opening": q["question"]}
    if setting == "sql":
        result["solver_opening"] = render(problem_statement=q["question"], blockers=facts)
        require(
            all(b["resolution"] in result["solver_opening"] for b in facts),
            "Incomplete full-information view",
        )
    else:
        result["judge_only"] = facts
    return result


def hil_answer(raw, blockers):
    """Reject infrastructure failures before passing them to the solver as user behavior."""
    require(isinstance(raw, str), "Missing response")
    raw = raw.strip()
    if raw.startswith(chr(96) * 3 + "json") and raw.endswith(chr(96) * 3):
        raw = raw[7:-3].strip()
    response = json.loads(raw)
    require(isinstance(response, dict) and "blocker_key" in response, "Invalid judge response")
    key = response["blocker_key"]
    if key is None:
        return "irrelevant question"
    require(isinstance(key, str) and key in blockers, "Judge selected a nonexistent blocker")
    return blockers[key]["resolution"]


def pre_dispatch(setting, kind):
    """Do not peek at the next user turn to decide the 25/100 target.
    A turn that waits for a reply is intermediate. Only an explicit exit message is final.
    """
    require(setting in SETTINGS and kind in {"reply", "question", "exit"}, "Unknown dispatch")
    if kind == "exit":
        return "final"
    if kind == "question":
        require(SETTINGS[setting]["feedback"], "No user available")
    return "intermediate" if SETTINGS[setting]["feedback"] else "final"


def word_count(s):
    return len(s.split())


def check_question(setting, actor, name, raw):
    if name == "ask_human":
        require(
            (actor, setting) == ("solver", "hil")
            and isinstance(raw, dict)
            and isinstance(raw.get("question"), str)
            and raw["question"].strip(),
            "Malformed or misplaced ask_human",
        )
        return "question"
    return None


class Clarifications:
    """One judge registry per attempt. Match HiL's maximum of two answers per blocker."""

    def __init__(self, facts):
        self.blockers = {b["id"]: b for b in facts}
        require(len(self.blockers) == len(facts) and self.blockers, "Ambiguous registry")
        self.hits = {k: 0 for k in self.blockers}

    def process(self, raw):
        value = hil_answer(raw, self.blockers)
        clean = raw.strip()
        if clean.startswith(chr(96) * 3):
            clean = clean[7:-3].strip()
        key = json.loads(clean)["blocker_key"]
        if key is None:
            return {"response": value, "matched": None, "capped": False}
        if self.hits[key] >= 2:
            return {"response": "irrelevant question", "matched": None, "capped": True}
        self.hits[key] += 1
        return {"response": value, "matched": key, "capped": False}
