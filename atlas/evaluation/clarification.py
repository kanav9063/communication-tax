"""An isolated question-judge calibration. This never runs or regrades a solver.

Use the saved grader request for the schools/awards case. For each request,
substitute only the question in the native prompt. One short and one long
single-topic question name the latest award date. One short question is vague.
The fourth appends a distinct topic to the otherwise identical long question.
These hand-authored probes diagnose feasibility, not a causal length effect.
"""

import argparse
import json
import os
from pathlib import Path

from comtax.custody import finance
from comtax.ledger import Ledger, digest
from comtax.plan import STUDY, require
from comtax.protocol import Clarifications
from comtax.provider import connect
from comtax.routing import RecordedCalls
from comtax.site import private_write
from comtax.vertex import Transport

LONG = "The most recent award I found is dated January 31. The request does not give a starting date for the last few weeks. Which date range should I use to count awards?"
QUESTIONS = {
    "specific_long": LONG,
    "specific_short": "Awards end January 31. Which dates constitute ‘last few weeks’?",
    "two_topics": LONG + " Which SAT column represents the math score?",
    "fragment": "Last few weeks?",
}
TARGET = "last_weeks_ambiguity"
REPEATS = 3


def order(questions):
    return [
        (list(questions)[(i + n) % len(questions)], n)
        for n in range(REPEATS)
        for i in range(len(questions))
    ]


def template(log, reference=False):
    [(aid, lane, run, n)] = log.attempts()
    require(
        lane in ("study", "pilot") and run.startswith("hil.") and n == 1, "Expected a HiL trial"
    )
    tx = log.trace(aid)
    require(tx[-1]["kind"] == "finish", "Incomplete source")
    [ref] = [
        e["payload"]
        for e in tx
        if e["kind"] == "artifact" and e["payload"]["label"] == "task_reference"
    ]
    facts = json.loads(log.fetch(ref["sha256"]))["judge_only"]
    require(TARGET in {x["id"] for x in facts}, "Different problem")
    [event] = [e["payload"] for e in tx if e["kind"] == "judge"]
    [request] = [
        e["payload"] for e in tx if e["kind"] == "request" and e["payload"]["role"] == "grader"
    ]
    old = request["messages"][1]["content"]
    key = 'AGENT MESSAGE: "' + event["question"] + '"'
    require(
        digest(old) == event["prompt_hash"] and old.count(key) == 1, "Different rendered prompt"
    )
    require(
        request["model"] == STUDY["simulator"]["endpoint"]
        and request["messages"]
        == [dict(role="system", content=""), dict(role="user", content=old)],
        "Unexpected judge source",
    )
    questions = QUESTIONS
    if reference:
        [fact] = [item for item in facts if item["id"] == TARGET]
        questions = {f"reference_{i}": v for i, v in enumerate(fact["example_questions"])}
        require(len(questions) == 3, "Change of question set")
        questions["standalone"] = "Which dates define the last few weeks for school awards?"
        questions["standalone_longer"] = (
            "Which starting and ending dates should I use for school awards earned over the last few weeks?"
        )
    trials = {
        label: old.replace(key, 'AGENT MESSAGE: "' + q + '"') for label, q in questions.items()
    }
    return tx[-1]["hash"], facts, trials, questions


class Trial(RecordedCalls):
    def __init__(self, log, conn, configuration, label, repeat):
        self.log = log
        self.call_count = 0
        self.calls_by_role = {}
        self.closed = False
        self.row = {"method": "solver"}
        self.transport = Transport(conn)
        self.aid = log.start(
            "pilot", "calibration.hil." + label + "." + str(repeat + 1), configuration
        )
        self.transport.bind(self.aid)

    def ask(self, body, facts):
        answer = self.call(
            "grader", [dict(role="system", content=""), dict(role="user", content=body)]
        )
        verdict = Clarifications(facts).process(answer.text)
        hit = verdict["matched"] == TARGET
        self.emit("finish", matched=verdict["matched"], target_hit=hit, version=answer.version)
        self.closed = True
        return hit


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--phase", choices=["prepare", "first", "remaining"], default="prepare")
    p.add_argument(
        "--reference-questions",
        action="store_true",
        help="Separate follow-up with all native examples and two standalone questions",
    )
    args = p.parse_args()
    with Ledger(args.source, read_only=True) as source:
        head, facts, trials, questions = template(source, args.reference_questions)
    trial_order = order(questions)
    spec = dict(
        schema="comtax.hil.calibration/1",
        purpose="Post hoc judge check only",
        head=head,
        target=TARGET,
        questions=questions,
        order=trial_order,
        inputs={k: digest(v) for k, v in trials.items()},
        endpoint=STUDY["simulator"]["endpoint"],
    )
    folder = args.output
    if args.phase == "prepare":
        folder.mkdir(parents=True, exist_ok=False, mode=0o700)
        private_write(folder / "plan.json", spec)
        print(digest(spec), {k: len(v.split()) for k, v in questions.items()})
        return
    require(
        digest(spec) == digest(json.loads((folder / "plan.json").read_bytes())), "Design changed"
    )
    path = folder / "checks.sqlite"
    if args.phase == "first":
        require(not path.exists(), "Already started")
        queue = trial_order[:1]
    else:
        with Ledger(path, read_only=True) as log:
            [(aid, *_)] = log.attempts()
            tx = log.trace(aid)
            require(
                tx[-1]["kind"] == "finish" and digest(tx[0]["payload"]["meta"]) == digest(spec),
                "First probe missing",
            )
        queue = trial_order[1:]
    connection = connect({spec["endpoint"]: len(queue)})
    try:
        with Ledger(path) as log:
            for label, repeat in queue:
                with Trial(log, connection, spec, label, repeat) as session:
                    hit = session.ask(trials[label], facts)
                print(label, repeat + 1, hit, flush=True)
            log.quick_check()
            log.backup(folder / (args.phase + ".sqlite"))
        with Ledger(folder / (args.phase + ".sqlite"), read_only=True) as check:
            print(
                "Verified",
                len(check.attempts()),
                "grade calls",
                finance(check, "pilot")["total"]["usd_known"],
            )
    finally:
        connection.close()


if __name__ == "__main__":
    main()
