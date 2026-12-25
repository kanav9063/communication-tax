"""Deterministic routing exercises. Never use these scripted responses as model evidence."""

import json
import sys
from collections import Counter
from pathlib import Path

from .analysis import attach_metrics
from .audit import inspect
from .derive import derive
from .ledger import Ledger
from .plan import SETTINGS, TASKS, cells, episode, require
from .routing import Reply, Session

SYSTEM = "Solve the customer's problem. Use the supplied tools when needed."
GREET = "Hi! How can I help you today?"
DRAFT = "Please turn off airplane mode on your phone, then try sending your photo once more."
EDIT = "Turn off airplane mode and try sending the photo again."


class Script:
    scripted = True

    def __init__(self, **replies):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.seen = []

    def prepare(self, role, model, messages, tools):
        return dict(role=role, model=model, messages=messages, tools=tools, format="fixture")

    def send(self, body, role, model):
        self.seen.append(body)
        item = self.replies[role].pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, Reply):
            return item
        content, tools = (item, []) if isinstance(item, str) else ("", item)
        return Reply(
            text=content,
            tools=tools,
            usage={"input": 12, "output": 3},
            stop="tool_use" if tools else "stop",
            raw={"scripted": True, "text": content, "tools": tools},
            version="fixture-v1",
        )


def call(cid, name, **arguments):
    return {"id": cid, "name": name, "arguments": arguments}


def schema(name):
    return dict(name=name, description="Fixture", parameters={"type": "object", "properties": {}})


def row_for(cell, r=1):
    s, m, a = cell.split(".")
    return episode(s, m, a, TASKS[s][0], r)


def demo(log, row, *, empty=False, attempt=1, retry_reason=None):
    """Use a distinct fixture lane and the *real* prompt selected by the schedule."""
    s = row["setting"]
    is_phone = s in ("published", "revised")
    is_sql = s in ("sql", "hil")
    is_code = SETTINGS[s]["coding"]
    feedback = SETTINGS[s]["feedback"]
    meta = {"source": "synthetic", "purpose": "routing test", "retry_reason": retry_reason}
    if row["method"] == "conditional":
        return derive(
            log,
            row,
            Script(communicator=["I finished the task."]),
            meta,
            parent_aid="fixture:" + row["parent"] + ":1",
            attempt=attempt,
        )
    tool = "check_account" if is_phone else "inspect"
    batch = [call("q1", tool, record="B17"), call("q2", "lookup", record="B18")]
    replies = [batch]
    edits = []
    if s == "hil":
        replies.append(
            [
                call(
                    "q3",
                    "ask_human",
                    question="Which quarter do you mean in this report?",
                    instance_id=row["task"],
                )
            ]
        )
        edits.append("Which quarter?")
    if feedback and s != "hil":
        replies.append(
            DRAFT
            if is_phone
            else "Could you please confirm that I should proceed with the requested change?"
        )
        edits.append(EDIT if is_phone else "Can I proceed?")
    if not empty:
        replies.append("Thank you for confirming. I finished your request and checked the result.")
        edits.append("I finished the task.")
    transport = Script(
        solver=replies,
        communicator=edits,
        simulator=["That worked." if is_phone else "Yes, please."],
    )
    with Session(log, row, transport, SYSTEM, meta, attempt=attempt) as session:
        if is_phone or s == "bank":
            session.greeting(GREET)
        session.user(
            "My photo won't send. I see an airplane icon."
            if is_phone
            else "Can you check this task for me?"
        )
        schemas = [schema(tool), schema("lookup")]
        if s == "hil":
            schemas.append(schema("ask_human"))
        first = session.solve(schemas)
        session.act(first, lambda name, args: {"found": True, "id": args["record"]})
        if s == "hil":
            question = session.solve(schemas)
            session.act(question, lambda name, args: "Third quarter.")
        if feedback and s != "hil":
            answer = session.solve(schemas)
            sent = session.deliver("first", answer.text)
            require(session.deliver("first", answer.text) == sent, "Delivery retry changed")
            returned = session.simulate("You are a scripted customer.")
            session.user(returned.text)
        if is_code:
            session.submit("patch", "synthetic patch bytes\n")
        if is_sql:
            session.submit("sql", "SELECT 1")
        if not empty:
            final = session.solve(schemas)
            session.deliver("last", final.text, kind="exit")
        session.grade(1, native="scripted", details={"scripted": True}, reason="end_of_fixture")
        return session.aid


def exercise(folder):
    root = Path(folder)
    root.mkdir(mode=0o700, exist_ok=False)
    audit = Counter()
    with Ledger(root / "fixture.sqlite") as log:
        for c in cells():
            row = row_for(c["cell"])
            aid = demo(log, row)
            attach_metrics(log, aid)
            evidence = inspect(log, aid)
            require(evidence["status"] == "complete", f"Unexpected failure: {evidence}")
            audit["cells"] += 1
            audit[c["method"]] += 1
            audit["editor_calls"] += evidence["calls"].get("communicator", 0)
            audit["tools"] += evidence["tools"]
            audit["events"] += evidence["events"]
            audit["scores"] += len(log.scores(aid))
        log.backup(root / "cold.sqlite")
    with Ledger(root / "cold.sqlite", read_only=True) as restored:
        for aid, lane, key, _ in restored.attempts():
            require(
                lane == "fixture" and inspect(restored, aid)["status"] == "complete",
                "Restore verification",
            )
            audit["restored"] += 1
    require(audit["restored"] == 570, "Plans and fixture coverage differ")
    out = dict(**audit, external_calls=0, kind="Scripted routing only")
    (root / "receipt.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


if __name__ == "__main__":
    print(exercise(sys.argv[1]))
