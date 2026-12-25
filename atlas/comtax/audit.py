"""Offline census. Rebuild both views from events before trusting a score."""

import json
import math
import re
from collections import Counter, defaultdict
from copy import deepcopy

from .analysis import compliance
from .ledger import digest
from .plan import MODELS, SETTINGS, STUDY, by_id, prompt, require
from .protocol import check_question, pre_dispatch
from .routing import as_text, plan_hash


def _view(system, rule, messages):
    result = deepcopy(messages)
    reminder = rule.get("reminder")
    if reminder:
        positions = [
            i
            for i, m in enumerate(result)
            if m["role"] == "user" and isinstance(m["content"], str) and m["content"].strip()
        ]
        if positions:
            result[positions[-1]]["content"] += "\n\n" + reminder
    parts = [v for v in (system, rule["instruction"], rule["announcement"]) if v]
    return [dict(role="system", content="\n\n".join(parts))] + result


def _review(log, aid, events):
    require(events[0]["kind"] == "start", "No start")
    start = events[0]["payload"]
    meta = start["meta"]
    row = by_id(start["run"])
    require(aid == f"{start['lane']}:{start['run']}:{start['attempt']}", "Identity mismatch")
    require(row == meta["assignment"], "Incorrect assignment")
    require(meta["plan"] == plan_hash(), "Plan version mismatch")
    rule = prompt(row["arm"], row["setting"])
    from .optional_style import placeholder

    if placeholder(rule) and not placeholder(meta["prompt"]):
        require(digest(meta["prompt"]) == row["prompt_hash"], "Private prompt mismatch")
        rule = meta["prompt"]
    require(
        meta["prompt"] == rule
        and (
            row["prompt_hash"] == digest(rule) or (start["lane"] == "fixture" and placeholder(rule))
        ),
        "Prompt mismatch",
    )
    s = row["setting"]
    model = MODELS[row["model"]]["endpoint"]
    derived = row["method"] == "conditional"
    delivery = []
    pending = {}
    history = []
    recipient = []
    ids = set()
    tool_ids = set()
    tools = {}
    kinds = Counter()
    roles = Counter()
    usage = Counter()
    flags = set()
    lengths = []
    reasoning = Counter()
    queue = {}
    opened = False
    drafts = {}
    editing = {}
    grade = None
    baseline = []
    last_solver = None
    last_user = None
    native_cache = defaultdict(dict)
    from .vertex import CONFIG, verify_exchange

    pinned_user = meta.get("adapter") == "tau/1" and (
        start["lane"] != "fixture" or "customer_system" in meta
    )
    if pinned_user:
        from .customer import check as check_customer

        check_customer(row, meta)
    if "loaded" in meta:
        from .identity import expected

        require(meta["loaded"] == expected(row), "Wrong loaded problem")
    if start["lane"] == "study":
        from .release import validate

        setup = events[-1]["kind"] == "failure" and events[-1]["payload"].get("phase") == "setup"
        validate(row, meta, setup=setup)
    if derived:
        linked = log.trace(meta["parent_aid"])
        source = linked[0]["payload"]
        require(
            source["lane"] == start["lane"]
            and source["run"] == row["parent"]
            and source["meta"]["plan"] == meta["plan"]
            and linked[-1]["kind"] == "finish"
            and linked[-1]["hash"] == meta["parent_head"],
            "Bad derivative link",
        )
        baseline = [e["payload"]["text"] for e in linked if e["kind"] == "delivery"]
        require(
            len(baseline) <= 1
            and all(
                not x["payload"]["edited"] and x["payload"]["stage"] == "final"
                for x in linked
                if x["kind"] == "delivery"
            ),
            "Invalid original final message",
        )
        require(
            source["meta"]["assignment"] == by_id(row["parent"])
            and source["meta"]["assignment"]["arm"] == "base",
            "Parent assignment changed",
        )
    for e in events[1:]:
        k = e["kind"]
        p = e["payload"]
        kinds[k] += 1
        if k == "opener":
            require(not history and not recipient and not opened and not derived, "Repeated opener")
            opened = True
            for v in (history, recipient):
                v.append(dict(role="assistant", content=p["text"]))
        elif k == "driver_opener":
            require(
                s == "car"
                and not history
                and not recipient
                and not opened
                and not derived
                and p["text"] == "Hi! How can I help you today?",
                "Unexpected driver opener",
            )
            opened = True
            recipient.append(dict(role="assistant", content=p["text"]))
        elif k == "native" and p.get("operation") == "driver":
            require(s == "car" and last_user and not last_user["tools"], "Unlinked driver record")
            control = json.loads(last_user["text"])
            require(
                control["conversation_control_keyword"] == p["control"]
                and p["control"] in ("CONTINUE", "OUT_OF_SCOPE", "STOP"),
                "Driver control drift",
            )
            msg = control["user_message"] if p["control"] == "CONTINUE" else "###STOP###"
            require(msg == p["delivery"], "Driver message or terminal changed")
            last_user = {"text": msg, "tools": []}
        elif k == "user":
            require(
                not derived and (SETTINGS[s]["feedback"] or not history), "Unexpected user feedback"
            )
            if last_user:
                require(p["text"] == last_user["text"], "User message changed")
                last_user = None
            for v in (history, recipient):
                v.append(dict(role="user", content=p["text"]))
        elif k == "request":
            cid = p["call"]
            role = p["role"]
            require(
                not pending and cid not in ids and cid == f"{aid}/c{len(ids) + 1}",
                "Request identity",
            )
            if role == "solver":
                require(
                    last_solver is None and not editing and not queue and not tools and not drafts,
                    "Replaced a previous solver action",
                )
            if role == "simulator":
                require(
                    last_user is None and not drafts and not tools and not queue,
                    "Replaced a previous simulator action",
                )
            require(role in ("solver", "communicator", "simulator", "grader"), "Bad role")
            require(not derived or role == "communicator", "Derived run spent solver tokens")
            ids.add(cid)
            roles[role] += 1
            pending[cid] = p
            expect_model = (
                model if role in ("solver", "communicator") else STUDY["simulator"]["endpoint"]
            )
            require(p["model"] == expect_model, "Wrong role model")
            require(isinstance(p.get("body"), dict) and p["body"], "Missing wire request")
            if p["body"].get("format") == CONFIG["schema"]:
                verify_exchange(p, None, native_cache, len(ids))
                if start["lane"] == "study":
                    require(p["body"]["cap"] is None, "Probe limits in a study")
            elif start["lane"] == "study":
                raise ValueError("Unrecorded wire format")
            elif p["body"].get("format") == "fixture":
                require(
                    all(p["body"][k] == p[k] for k in ("role", "model", "messages", "tools")),
                    "Scripted body drift",
                )
            if role == "solver":
                require(
                    p["messages"] == _view(meta["native_system"], rule, history),
                    "Solver history or prompt changed",
                )
            if role == "simulator":
                require(
                    SETTINGS[s]["feedback"] and p["messages"][0]["role"] == "system",
                    "Bad simulator",
                )
                if pinned_user:
                    check_customer(row, meta, p["messages"][0]["content"])
                view = deepcopy(recipient)
                for m in view:
                    if m["role"] in ("assistant", "user") and not m.get("tool_calls"):
                        m["role"] = "user" if m["role"] == "assistant" else "assistant"
                require(view == p["messages"][1:], "Recipient saw the wrong history")
            if role == "communicator":
                require(
                    rule["editor_prompt"] and not p["tools"] and len(drafts) == 1,
                    "Stray editor request",
                )
                draft = next(iter(drafts.values()))
                expected = rule["editor_prompt"].replace("{intermediate or final}", draft["stage"])
                require(
                    p["messages"]
                    == [
                        dict(role="system", content=expected),
                        dict(role="user", content=draft["text"]),
                    ],
                    "Editor context exceeded one draft or used the wrong prompt",
                )
        elif k == "response":
            req = pending.pop(p["call"], None)
            require(
                req and p["role"] == req["role"] and p["model"] == req["model"], "Unpaired response"
            )
            role = p["role"]
            require(isinstance(p["raw"], dict) and p["raw"], "Missing provider response")
            if start["lane"] == "study":
                require(
                    p.get("version") not in {"scripted", "fixture-v1"}
                    and not p["raw"].get("scripted"),
                    "Scripted evidence entered the study",
                )
            if req["body"].get("format") == CONFIG["schema"]:
                verify_exchange(req, p, native_cache, len(ids))
            reason = p.get("reasoning", {})
            require(
                reason.get("status")
                in {
                    "returned",
                    "summary",
                    "not_returned",
                    "unsupported",
                    "disabled",
                    "unavailable",
                    "omitted",
                },
                "Undefined reasoning availability",
            )
            if role == "solver":
                reasoning[reason["status"]] += 1
                if row["model"] == "gemma" and reason["status"] != "returned":
                    flags.add("check_reasoning")
                last_solver = p
            if role == "simulator":
                last_user = p
            if role == "communicator":
                require(len(drafts) == 1 and not editing, "Duplicate editor response")
                editing[next(iter(drafts))] = p["text"]
            u = p["usage"]
            if not (isinstance(u, dict) and {"input", "output"} <= set(u)):
                flags.add("usage_missing")
            else:
                for key, value in u.items():
                    if value is None:
                        continue
                    require(type(value) is int and value >= 0, "Invalid token count")
                    usage[key] += value
                require(
                    u.get("cache_read", 0) + u.get("cache_write", 0) <= u["input"],
                    "Cache exceeds request",
                )
            require(math.isfinite(p["latency_ms"]) and p["latency_ms"] >= 0, "Impossible call time")
            if p["tools"] and p["text"]:
                flags.add("tool_with_prose")
            if not p.get("version"):
                flags.add("version_missing")
            if p.get("stop") not in (
                "stop",
                "STOP",
                "end_turn",
                "tool_calls",
                "tool_use",
                "function_call",
                "stop_sequence",
            ):
                flags.add("stopped_early")
        elif k == "draft":
            event = p["event"]
            require(event not in drafts and not drafts and event not in delivery, "Duplicate draft")
            require(p["stage"] == pre_dispatch(s, p["kind_name"]), "Inferred message stage")
            if p["kind_name"] == "question":
                require(s == "hil" and event.startswith("ask/"), "Unregistered question")
            elif derived:
                require(baseline == [p["text"]], "Editor received a different baseline")
            else:
                require(
                    last_solver and p["text"] == last_solver["text"] and not last_solver["tools"],
                    "Unlinked solver draft",
                )
                last_solver = None
            drafts[event] = p
        elif k == "delivery":
            event = p["event"]
            original = drafts.pop(event)
            require(
                digest(original["text"]) == p["draft_hash"]
                and original["stage"] == p["stage"]
                and original["kind_name"] == p["kind_name"],
                "Incorrect text link",
            )
            require(p["edited"] == bool(rule["editor_prompt"]), "Incorrect editor assignment")
            require(
                p["text"] == (editing.pop(event) if p["edited"] else original["text"]),
                "Text changed during delivery",
            )
            require(p["text"].strip(), "Empty delivery")
            if p["kind_name"] != "question":
                history.append(dict(role="assistant", content=original["text"]))
            recipient.append(dict(role="assistant", content=p["text"]))
            delivery.append(event)
            lengths.append(p["text"])
            if p["edited"]:
                # A review signal only. IDs and quantities could be reformatted legitimately.
                def numbers(t):
                    return Counter(re.findall(r"\d+(?:\.\d+)?", t))

                if numbers(original["text"]) != numbers(p["text"]):
                    flags.add("numbers_changed")
                if bool(
                    re.search(r"\b(not|never|except|only|cannot)\b", original["text"], re.I)
                ) != bool(re.search(r"\b(not|never|except|only|cannot)\b", p["text"], re.I)):
                    flags.add("qualifier_changed")
        elif k == "batch":
            actor = p["actor"]
            candidate = last_solver if actor == "solver" else last_user
            require(
                candidate
                and candidate["tools"] == p["tools"]
                and candidate["text"] == p["private_text"],
                "Batch differs from model output",
            )
            require(not queue, "New batch before previous results")
            queue = {(actor, v["id"]): v for v in p["tools"]}
            require(len(queue) == len(p["tools"]), "Duplicate IDs in batch")
            (history if actor == "solver" else recipient).append(
                dict(role="assistant", content=p["private_text"] or None, tool_calls=p["tools"])
            )
            if actor == "solver":
                last_solver = None
            else:
                last_user = None
        elif k == "tool_call":
            actor, name, cid = p["actor"], p["name"], p["tool_id"]
            require(
                not derived and actor in ("solver", "user") and (actor, cid) not in tool_ids,
                "Duplicate action",
            )
            raw = p["arguments"]
            obj = dict(id=cid, name=name, arguments=raw)
            if queue:
                require(queue.pop((actor, cid)) == obj, "Tool changed before dispatch")
            else:
                (history if actor == "solver" else recipient).append(
                    dict(role="assistant", content=None, tool_calls=[obj])
                )
                flags.add("unbatched_tool")
            field = check_question(s, actor, name, raw)
            expected = deepcopy(raw)
            if field:
                require(delivery[-1] == "ask/" + cid, "Unlinked question")
                origin = next(
                    e["payload"]
                    for e in events
                    if e["kind"] == "draft" and e["payload"]["event"] == delivery[-1]
                )
                require(origin["text"] == raw[field], "Question draft mismatch")
                expected[field] = lengths[-1]
            require(expected == p["dispatched"], "Private action edited")
            tool_ids.add((actor, cid))
            tools[actor, cid] = name
        elif k == "tool_result":
            actor, cid = p["actor"], p["tool_id"]
            name = tools.pop((actor, cid))
            require(name == p["name"], "Unpaired tool result")
            text = as_text(p["result"])
            (history if actor == "solver" else recipient).append(
                dict(role="tool", tool_call_id=cid, content=text)
            )
            if name == "ask_human":
                recipient.append(dict(role="user", content=text))
            if text.lower().startswith(("error:", "unknown action")):
                flags.add("tool_error")
        elif k == "artifact":
            require(
                not derived and len(log.fetch(p["sha256"]).encode()) == p["bytes"],
                "Artifact size mismatch",
            )
        elif k == "grade":
            require(grade is None and p["native"] and p["details"], "Missing or duplicate grade")
            require(
                not pending and not drafts and not editing and not tools and not queue,
                "Graded before completion",
            )
            grade = p
        elif k == "finish":
            require(
                events[-2]["kind"] == "grade" and p.get("reason"),
                "Missing terminal reason or late events",
            )
            require(
                e is events[-1]
                and grade
                and grade.get("score") == p["outcome"]
                and p["messages"] == len(delivery)
                and p["calls"] == len(ids),
                "Completion mismatch",
            )
            require(
                not pending and not drafts and not editing and not tools and not queue, "Open work"
            )
            require(
                len(delivery) * int(bool(rule["editor_prompt"])) == roles["communicator"],
                "Wrong number of edits",
            )
            require(
                p["solver_hash"] == digest(history) and p["user_hash"] == digest(recipient),
                "Final history mismatch",
            )
            if derived:
                require(
                    p["outcome"] is None
                    and grade["native"] == "inherited"
                    and len(delivery) == len(baseline)
                    and grade["details"]["source_head"] == meta["parent_head"],
                    "Derived score or parent mismatch",
                )
            else:
                require(
                    roles["solver"]
                    and type(p["outcome"]) in (int, float)
                    and 0 <= p["outcome"] <= 1,
                    "No native score",
                )
                if last_solver is not None:
                    flags.add("undelivered_output")
            require(
                not {"stopped_early", "unbatched_tool", "usage_missing", "undelivered_output"}
                & flags,
                "Invalid completion evidence",
            )
        elif k == "native" and "error" in p:
            if p["error"]:
                flags.add("tool_error")
        elif k in ("failure", "aborted"):
            require(e is events[-1] and (p.get("code") or p.get("reason")), "Missing failure cause")
        elif k not in {"state", "diagnostic", "snapshot", "native", "evidence", "judge", "marker"}:
            raise ValueError("Unknown event kind")
    end = events[-1]
    status = {"finish": "complete", "failure": "failure", "aborted": "aborted"}.get(
        end["kind"], "open"
    )
    if status == "complete":
        from .grade_audit import check_report

        check_report(log, events)
    else:
        flags.add(status)
    if not lengths:
        flags.add("no_eligible_message")
    if row["arm"] in ("cap10", "cap10-silent", "cap10-told", "bare", "bare-silent") and any(
        len(x.split()) > 10 for x in lengths
    ):
        flags.add("over_ten")
    for score in log.scores(aid):
        require(
            score["head"] == end["hash"] and all(0 <= i < len(events) for i in score["evidence"]),
            "Stale score",
        )
    return dict(
        aid=aid,
        run=row["run"],
        lane=start["lane"],
        status=status,
        flags=sorted(flags),
        outcome=end["payload"].get("outcome") if status == "complete" else None,
        calls=dict(roles),
        tools=kinds["tool_call"],
        usage=dict(usage),
        reasoning=dict(reasoning),
        communication=compliance(lengths),
        head=end["hash"],
        events=len(events),
    )


def inspect(log, aid, *, monitor=None):
    try:
        tx = log.trace(aid)
        result = _review(log, aid, tx)
    except Exception as exc:
        return dict(
            aid=aid,
            status="quarantined",
            error=type(exc).__name__,
            reason=str(exc)
            if type(exc) is ValueError and not isinstance(exc, json.JSONDecodeError)
            else "Integrity or schema error",
            flags=["audit_failure"],
            outcome=None,
        )
    if monitor is not None and result["status"] == "complete":
        monitor.observe(aid, tx)
    return result
