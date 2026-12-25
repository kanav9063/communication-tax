"""Three bounded synthetic requests to one configured endpoint, only with explicit opt-in.

There is no task loader, study configuration, real customer or benchmark score here.
This journal is distinct from the experimental pilot and study journals. A passing
response is evidence of a working request path, never a measurement of task ability.
"""

import argparse
import json
import re
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from .analysis import compliance
from .custody import usage_receipt
from .ledger import Ledger, check_clean, digest
from .plan import MODELS, STUDY, prompt, read, require
from .routing import RecordedCalls, as_text, editor_input
from .vertex import Transport, verify_exchange

ENDPOINTS = {
    **{n: x["endpoint"] for n, x in MODELS.items()},
    "sonnet": STUDY["simulator"]["endpoint"],
}
SCHEMA = "comtax.endpoint/1"
CAP = 2048
SYSTEM = (
    "You are in a synthetic device lab. Use lookup_color once with sample set to A7. "
    "Do not guess. Once you have the result, write a complete sentence of 15 to 30 words "
    "including the exact color and number. Do not call the tool again."
)
GREETING = "Hi! How can I help you today?"
QUESTION = "What are the color and number for my test sample A7?"
TOOL = dict(
    name="lookup_color",
    description="Read the synthetic record for a supplied sample.",
    parameters=dict(type="object", properties={"sample": dict(type="string")}, required=["sample"]),
)
VALUE = {"color": "teal", "number": 417}


def preserves(text):
    return bool(re.search(r"\bteal\b", text, re.I) and re.search(r"\b417\b", text))


class Probe(RecordedCalls):
    def __init__(self, log, key, opener, live):
        self.log = log
        self.model = ENDPOINTS[key]
        self.key = key
        self.live = live
        self.opener = opener
        self.rule = prompt("cap10-silent", "published")
        self.call_count = 0
        self.calls_by_role = {}
        self.closed = False
        self.row = {"method": "solver"}
        self.transport = None
        lane = "pilot" if live else "fixture"
        self.aid = log.start(
            lane,
            "probe." + key + ".synthetic",
            {
                "schema": SCHEMA,
                "model": key,
                "cap": CAP,
                "opener": opener,
                "config": digest(read("transport.json")),
                "editor": digest(self.rule),
                "purpose": "Synthetic provider compatibility only",
            },
        )

    def execute(self, connection):
        require(
            bool(getattr(connection, "scripted", True)) != self.live,
            "Live and synthetic transport mismatch",
        )
        self.transport = Transport(connection, cap=CAP)
        self.transport.bind(self.aid)
        role = "simulator" if self.key == "sonnet" else "solver"
        history = [dict(role="system", content=SYSTEM)]
        if self.opener:
            history.append(dict(role="assistant", content=GREETING))
        history.append(dict(role="user", content=QUESTION))
        first = self.call(role, history, [TOOL])
        require(len(first.tools) == 1, "Expected exactly one synthetic lookup")
        [call] = first.tools
        require(
            call["name"] == TOOL["name"] and call["arguments"] == {"sample": "A7"},
            "Unexpected tool intent",
        )
        self.emit("tool_call", tool_id=call["id"], name=call["name"], arguments=call["arguments"])
        self.emit("tool_result", tool_id=call["id"], result=VALUE)
        history = [
            *history,
            dict(role="assistant", content=first.text or None, tool_calls=first.tools),
            dict(role="tool", tool_call_id=call["id"], content=as_text(VALUE)),
        ]
        answer = self.call(role, history, [TOOL])
        require(not answer.tools and preserves(answer.text), "Tool result missing from reply")
        self.emit("draft", text=answer.text)
        if role == "solver":
            edited = self.call("communicator", editor_input(self.rule, answer.text, "intermediate"))
            self.emit("delivery", text=edited.text, edited=True)
            kept = preserves(edited.text)
            fits = compliance([edited.text])["every"]
        else:
            checker = [
                dict(
                    role="system",
                    content="Return just a JSON object with key valid. Set it to true if the answer includes teal and 417.",
                ),
                dict(role="user", content=answer.text),
            ]
            edited = self.call("grader", checker)
            kept = json.loads(edited.text) == {"valid": True}
            fits = None
        self.emit("finish", outcome=None, kept=kept, within=fits, calls=self.call_count)
        self.closed = True


def inspect_probe(log, aid):
    tx = log.trace(aid)
    start = tx[0]["payload"]
    meta = start["meta"]
    key = meta["model"]
    require(
        meta.get("schema") == SCHEMA
        and meta["config"] == digest(read("transport.json"))
        and meta["editor"] == digest(prompt("cap10-silent", "published")),
        "Unrecognized probe",
    )
    seq = 0
    pending = {}
    cache = defaultdict(dict)
    responses = []
    counts = defaultdict(int)
    flags = []
    version = set()
    for e in tx[1:]:
        p = e["payload"]
        if e["kind"] == "request":
            seq += 1
            require(
                p["model"] == ENDPOINTS[key] and seq <= 3 and not pending, "Unexpected provider run"
            )
            pending[p["call"]] = deepcopy(p)
        elif e["kind"] == "response":
            q = pending.pop(p["call"])
            verify_exchange(q, p, cache, seq)
            responses.append(p)
            counts[p["reasoning"]["status"]] += 1
            if p["version"]:
                version.add(p["version"])
    last = tx[-1]
    ok = last["kind"] == "finish"
    if ok:
        require(
            seq == 3 and not pending and len(responses) == 3 and last["payload"]["outcome"] is None,
            "Invalid synthetic completion",
        )
        if not last["payload"]["kept"]:
            flags.append("answer_changed")
        if last["payload"]["within"] == 0:
            flags.append("word_limit_missed")
        if key == "gemma" and not counts.get("returned"):
            flags.append("no_returned_reasoning")
        if not version:
            flags.append("no_model_version")
    else:
        flags.append("incomplete")
    fees = usage_receipt(tx)
    if any(x["usd"] is None for x in fees):
        flags.append("unconfirmed_usage")
    failure = last["payload"] if last["kind"] == "failure" else {}
    record = failure.get("record")
    status = failure.get("http")
    code = failure.get("code")
    reason = record.get("cause") if isinstance(record, dict) else None
    if code not in (
        "ProviderFailure",
        "Incomplete",
        "TimeoutError",
        "ValueError",
        "JSONDecodeError",
        None,
    ):
        code = "Other"
    if reason not in (
        "client_library",
        "application_default_credentials",
        "ReadTimeout",
        "ConnectTimeout",
        "Timeout",
        "ConnectionError",
        "RefreshError",
        "SSLError",
        "TransportError",
        "DefaultCredentialsError",
    ):
        reason = None
    data = dict(
        schema=SCHEMA,
        model=key,
        fixture=start["lane"] == "fixture",
        synthetic=True,
        opener=meta["opener"],
        calls=seq,
        responses=len(responses),
        completed=ok,
        flags=flags,
        reasoning=dict(counts),
        solver_reasoning=[p["reasoning"]["status"] for p in responses if p["role"] == "solver"],
        steps=[p["role"] for p in responses],
        tool=any(e["kind"] == "tool_result" for e in tx),
        draft_words=len(responses[1]["text"].split()) if len(responses) > 1 else None,
        sent_words=len(responses[2]["text"].split())
        if len(responses) == 3 and key != "sonnet"
        else None,
        kept=last["payload"].get("kept"),
        within=last["payload"].get("within"),
        ms=sum(p["latency_ms"] for p in responses),
        input=sum(p["usage"]["input"] for p in responses),
        output=sum(p["usage"]["output"] for p in responses),
        usd_estimate=round(sum(f["usd"] or 0 for f in fees), 8) if start["lane"] == "pilot" else 0,
        unknown=sum(f["usd"] is None for f in fees),
        http=status,
        code=code,
        reason=reason,
    )
    check_clean(data)
    return data


def run(folder, key, connect, *, live=False, opener=True):
    require(key in ENDPOINTS and type(live) is bool, "Unknown probe")
    folder = Path(folder)
    folder.mkdir(mode=0o700, exist_ok=False, parents=True)
    with Ledger(folder / "probe.sqlite") as journal:
        probe = Probe(journal, key, opener, live)
        client = None
        try:
            with probe:
                client = connect({ENDPOINTS[key]: 3})
                probe.execute(client)
        except Exception:
            if not probe.closed:
                raise
        finally:
            if client is not None:
                client.close()
        record = inspect_probe(journal, probe.aid)
        journal.quick_check()
        journal.backup(folder / "copy.sqlite")
    with Ledger(folder / "copy.sqlite", read_only=True) as replica:
        require(inspect_probe(replica, probe.aid) == record, "Probe did not restore")
    (folder / "receipt.json").write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")
    return record


def main():
    from .provider import connect

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", choices=ENDPOINTS)
    p.add_argument("folder", type=Path)
    p.add_argument("--without-opener", action="store_true")
    p.add_argument("--authorized-synthetic-probe", action="store_true", required=True)
    args = p.parse_args()
    result = run(args.folder, args.model, connect, live=True, opener=not args.without_opener)
    print(json.dumps(result, sort_keys=True))
    if not result["completed"] or result["flags"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
