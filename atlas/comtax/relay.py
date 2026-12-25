"""One assignment over anonymous pipes. The adapter cannot choose an HTTP endpoint.

Only a dedicated worker gets the pipes. Never inherit them in an agent shell.
The host rebuilds the outgoing body from the local journal and checks it against
the worker's digest before using an explicitly bounded connection. No daemon.
"""

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from .audit import inspect
from .dispatch import endpoints, execute, validate_job
from .ledger import Ledger, check_clean, digest, wire
from .plan import MODELS, STUDY, prompt, require
from .provider import MAX_BODY, strict_json
from .release import validate
from .routing import apply_instruction, editor_input
from .vertex import ProviderFailure, Transport, visible

MAX_LINE = MAX_BODY * 2


def send(stream, frame):
    data = wire(frame)
    require(len(data) <= MAX_LINE, "Frame too large")
    total = stream.write(data + b"\n")
    require(total == len(data) + 1, "Truncated frame")
    stream.flush()


def receive(stream):
    msg = stream.readline(MAX_LINE + 2)
    require(0 < len(msg) <= MAX_LINE + 1 and msg.endswith(b"\n"), "Worker closed or invalid frame")
    return strict_json(msg)


class Pipe:
    def __init__(self, source, out, scripted):
        self.source = source
        self.out = out
        self.scripted = scripted
        self.seq = 0

    def post(self, model, body):
        self.seq += 1
        send(self.out, dict(kind="ready", model=model, sequence=self.seq, request=digest(body)))
        record = receive(self.source)
        require(record.get("sequence") == self.seq, "Reply for another request")
        if record["kind"] == "response":
            return record["response"]
        require(record["kind"] == "failure", "Unexpected reply type")
        err = record["error"]
        raise ProviderFailure(
            err["message"],
            status=err.get("status"),
            record=err.get("record"),
            retryable=err.get("retryable"),
        )


class Mirror:
    """Second serializer. Private continuation blocks stay in the two trusted processes."""

    def __init__(self, job, client, limits):
        row = validate_job(job)
        require((job["lane"] == "fixture") is client.scripted, "Mismatched relay lane")
        require(
            limits
            and set(limits) <= endpoints(row)
            and all(type(n) is int and n > 0 for n in limits.values()),
            "Unauthorized endpoint or request count",
        )
        self.row = row
        self.job = job
        self.limits = dict(limits)
        self.used = Counter()
        self.aid = f"{job['lane']}:{job['run']}:{job['attempt']}"
        self.offset = 0
        self.head = "0" * 64
        self.sequence = 0
        self.client = client
        self.serializer = Transport(self)
        self.serializer.bind(job["run"])
        self.answer = None
        self.rule = prompt(row["arm"], row["setting"])
        self.system = None
        self.user_hash = None

    def post(self, model, body):
        self.answer = self.client.post(model, body)
        return self.answer

    def check(self, log, frame):
        num = self.sequence + 1
        require(
            frame.get("kind") == "ready" and frame.get("sequence") == num,
            "Duplicate or missing send",
        )
        part = log.since(self.aid, self.offset, self.head)
        require(
            part
            and part[-1]["kind"] == "request"
            and sum(e["kind"] == "request" for e in part) == 1,
            "Request was not committed exactly once",
        )
        if not self.offset:
            h = part[0]
            m = h["payload"]["meta"]
            require(
                h["kind"] == "start"
                and m["assignment"] == self.row
                and m["runtime_hash"] == self.job["runtime"]
                and m["plan"] == self.job["plan"]
                and m["pinned_problem"] == self.job["task"]
                and m["prompt"] == self.rule
                and all(m.get(k) == v for k, v in self.job["metadata"].items()),
                "Worker and host disagree",
            )
            if self.job["lane"] == "study":
                validate(self.row, m)
            if self.row["method"] == "solver":
                require(m.get("loaded") == self.job["task"], "Wrong problem at send")
            if self.row["setting"] in ("published", "revised", "bank") and (
                m.get("adapter") == "tau/1" or self.job["lane"] != "fixture"
            ):
                from .customer import check

                check(self.row, m)
                self.user_hash = m["customer_system"]
            self.system = apply_instruction(self.rule, m["native_system"], [])[0]
        else:
            prior = [e["payload"] for e in part if e["kind"] == "response"]
            require(
                len(prior) == 1
                and prior[0]["call"] == self.aid + "/c" + str(num - 1)
                and prior[0]["raw"] == visible(self.answer),
                "Previous reply was not captured",
            )
        r = part[-1]["payload"]
        role = r["role"]
        require(role in ("solver", "communicator", "simulator", "grader"), "Unknown role")
        if role == "solver":
            require(r["messages"][0] == self.system, "Solver rule differs from the assignment")
        elif role == "communicator":
            draft = part[-2]
            require(
                draft["kind"] == "draft" and not r["tools"] and self.rule["editor_prompt"],
                "Unexpected editor call",
            )
            item = draft["payload"]
            require(
                r["messages"] == editor_input(self.rule, item["text"], item["stage"]),
                "Only the registered instruction and draft may reach the editor",
            )
        elif role == "grader":
            require(
                self.row["setting"] in ("car", "hil") and not r["tools"], "Grader not planned here"
            )
        elif role == "simulator":
            if self.user_hash:
                require(
                    digest(r["messages"][0]["content"]) == self.user_hash, "Wrong customer at send"
                )
            require(
                self.row["setting"] in ("car", "dialogue", "published", "revised", "bank"),
                "Unexpected simulator",
            )
        if self.row["method"] == "conditional":
            require(role == "communicator", "An edit may not use a solver")
        model = (
            MODELS[self.row["model"]]["endpoint"]
            if role in ("solver", "communicator")
            else STUDY["simulator"]["endpoint"]
        )
        require(
            model == r["model"] == frame["model"] and self.used[model] < self.limits.get(model, 0),
            "Wrong endpoint or request limit reached",
        )
        require(r["call"] == self.aid + "/c" + str(num), "Wrong call number")
        receipt = self.serializer.prepare(role, model, r["messages"], r["tools"])
        require(
            receipt == r["body"] and digest(self.serializer.pending[1]) == frame["request"],
            "Request body differs from the committed transcript",
        )
        self.head = part[-1]["hash"]
        self.offset += len(part)
        self.sequence = num
        return receipt, role, model

    def process(self, log, frame):
        receipt, role, model = self.check(log, frame)
        self.used[model] += 1
        self.answer = None
        try:
            self.serializer.send(receipt, role, model)
        except ProviderFailure as exc:
            record = dict(
                message=str(exc), record=exc.record, status=exc.status, retryable=exc.retryable
            )
            try:
                check_clean(record)
            except ValueError:
                record = dict(message="Unsafe provider failure record omitted", retryable=False)
            return dict(kind="failure", sequence=self.sequence, error=record)
        check_clean(visible(self.answer))
        return dict(kind="response", sequence=self.sequence, response=self.answer)

    def finish(self, log, frame):
        require(frame["aid"] == self.aid, "Wrong terminal run")
        rec = inspect(log, self.aid)
        require(
            rec["status"] == "complete"
            and rec["head"] == frame["head"]
            and sum(rec["calls"].values()) == self.sequence,
            "Worker result failed independent replay",
        )
        responses = [
            e["payload"]
            for e in log.since(self.aid, self.offset, self.head)
            if e["kind"] == "response"
        ]
        if self.sequence:
            require(
                len(responses) == 1 and responses[0]["raw"] == visible(self.answer),
                "Last response differs from provider",
            )
        require(len(log.scores(self.aid)) >= 10, "Diagnostics missing")
        return rec


def serve(source, out, journal, job, client, limits):
    """Called once by the owner of a resource-limited worker process."""
    guard = Mirror(job, client, limits)
    send(out, job)
    while True:
        request = receive(source)
        if request["kind"] == "stopped":
            raise RuntimeError("Adapter stopped. Review the attempt and private worker log.")
        with Ledger(journal, read_only=True) as log:
            if request["kind"] == "done":
                return guard.finish(log, request)
            try:
                response = guard.process(log, request)
            except Exception:
                send(
                    out,
                    dict(
                        kind="failure",
                        sequence=request.get("sequence"),
                        error=dict(message="Host refused a request", retryable=False),
                    ),
                )
                raise
        send(out, response)
        if response["kind"] == "failure":
            raise RuntimeError("Provider failed. Inspect the recorded incident before retrying.")


def worker(source, out, journal, inputs, car_mock):
    job = receive(source)
    row = validate_job(job)
    require(
        row["setting"] in ("published", "revised", "bank", "car", "sql", "hil")
        or row["method"] == "conditional",
        "Coding requires its separate workspace controller",
    )
    client = Pipe(source, out, job["lane"] == "fixture")
    with Ledger(journal) as log:
        rec = execute(log, job, client, inputs=inputs, car_mock=car_mock)
        send(out, dict(kind="done", aid=rec["aid"], head=rec["head"]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("journal", type=Path)
    p.add_argument("--inputs", default="/inputs")
    p.add_argument("--car-mock", default="/car/mock_data")
    args = p.parse_args()
    os.umask(0o077)
    # Isolate native stdout and stderr from the private protocol. Diagnostic output
    # belongs in the operator's protected worker log, never the public console.
    with os.fdopen(os.dup(1), "wb") as out:
        os.dup2(2, 1)
        try:
            worker(sys.stdin.buffer, out, args.journal, args.inputs, args.car_mock)
        except Exception as exc:
            send(out, dict(kind="stopped", error=type(exc).__name__))
            raise SystemExit(2) from None


if __name__ == "__main__":
    main()
