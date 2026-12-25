"""Did the right participant take the action? Which policy documents were retrieved?"""

import re
from collections import Counter

from comtax.ledger import digest
from comtax.plan import require

from .trace import count, score

LABELS = {
    "tau.solver_errors": "Solver invocations reported as errors by the native tool runner. Excludes simulator errors.",
    "tau.customer_errors": "Simulated customer invocations reported as errors by the native tool runner.",
    "tau.cross_role": "Solver calls absent from this solver tool list and present in the most recent customer tool list.",
    "tau.unknown": "Solver calls absent from both current tool lists. Excludes calls to known customer tools.",
    "tau.same_tool_later": "Distinct cross-role tool names the customer subsequently used successfully after an intervening delivery. Observed sequence only.",
    "tau.reference_coverage": "Fraction of listed reference actions with a matching actor, name and argument object and no native execution error. One credit per listed occurrence. Alternative solutions can receive lower coverage.",
    "tau.state_changes": "Invocations that changed a recorded account or device database, counted once per call.",
    "phone.status_before_change": "At least one customer diagnostic before the first database change, or by termination if nothing changed.",
    "phone.retested": "A successful customer MMS or speed test after the last state change on a task graded on that capability. Null without an eligible assertion or change.",
    "phone.solver_transfer_outside_reference": "A solver transfer attempt on an episode without a transfer in its reference. This does not establish that the transfer was inappropriate.",
    "bank.returned_documents": "Unique IDs in successful KB_search and grep outputs. A returned document need not have been used.",
    "bank.listed_documents": "Number of distinct document IDs listed by the benchmark for this problem.",
    "bank.listed_found": "Number of listed documents returned at least once by either search tool.",
    "bank.document_coverage": "Fraction of the task's listed document IDs returned at least once by either search tool. Denominator is per task.",
    "bank.before_change": "Fraction of listed documents returned before the first observed account change, from either actor. Null when no change occurred.",
    "bank.new_evidence_searches": "Successful search calls adding at least one previously unseen listed document.",
    "bank.duplicate_results": "Successful searches returning the same nonempty set of document IDs as a previous search. Order and timing are ignored.",
    "bank.first_change": "At least one call by either actor changed the account database.",
}

# Anchor to the native ranked-result format. Documents can have parentheses and spaces.
DOC = re.compile(r"^\d+\. [^\n]*\n   ID: ([^\n]+)\n   Score: [-+.\deE]+\n   Content:", re.M)


def document_ids(text):
    require(isinstance(text, str), "Non-text Banking result")
    if text.startswith(("No relevant documents found.", "No matches found for pattern:")):
        return []
    ids = DOC.findall(text)
    require(ids and all(x.startswith("doc_") for x in ids), "Unrecognized Banking search format")
    return ids


def coverage(trace):
    ref = trace.reference
    if not ref:
        return score(None, [])
    actions = (ref.get("evaluation_criteria") or {}).get("actions") or []
    expected = Counter((a["requestor"], a["name"], digest(a["arguments"])) for a in actions)
    matches = []
    for a in trace.actions:
        key = ("assistant" if a.actor == "solver" else "user", a.name, digest(a.args))
        if a.accepted and expected[key]:
            matches.append(a)
            expected[key] -= 1
    return score(len(matches) / len(actions) if actions else None, matches, listed=len(actions))


def common(t):
    agents = [a for a in t.actions if a.actor == "solver"]
    users = [a for a in t.actions if a.actor == "user"]
    bad = [a for a in agents if a.name not in a.offered]
    crossed = [a for a in bad if a.name in a.other]
    witnesses = []
    names = set()
    for a in crossed:
        for u in users:
            if u.name != a.name or not u.accepted or u.pos <= a.end or a.name in names:
                continue
            delivery = next((n for n in t.delivered if a.end < n < u.pos), None)
            if delivery is not None:
                names.add(a.name)
                witnesses.extend([a, delivery, u])
                break
    changed = [a for a in t.actions if a.state and a.state["changed"]]
    return {
        "tau.solver_errors": count([a for a in agents if a.error]),
        "tau.customer_errors": count([a for a in users if a.error]),
        "tau.cross_role": count(crossed),
        "tau.unknown": count([a for a in bad if a.name not in a.other]),
        "tau.same_tool_later": score(
            len(names), witnesses, eligible=len({a.name for a in crossed})
        ),
        "tau.state_changes": count(changed) if t.has_states() else score(None, []),
        "tau.reference_coverage": coverage(t),
    }


def phone(t):
    criteria = (t.reference or {}).get("evaluation_criteria") or {}
    changes = [a for a in t.actions if a.state and a.state["changed"]]
    inspected = [
        a
        for a in t.actions
        if a.actor == "user"
        and a.accepted
        and (a.name.startswith("check_") or a.name in ("run_speed_test", "can_send_mms"))
        and (not changes or a.end < changes[0].pos)
    ]
    targets = {"assert_can_send_mms": "can_send_mms", "assert_internet_speed": "run_speed_test"}
    expected = {
        targets[x["func_name"]]
        for x in criteria.get("env_assertions") or []
        if x["func_name"] in targets
    }
    retests = [
        a
        for a in t.actions
        if changes
        and a.actor == "user"
        and a.accepted
        and a.name in expected
        and a.pos > changes[-1].end
    ]
    planned = any(a["name"] == "transfer_to_human_agents" for a in (criteria.get("actions") or []))
    transfer = [
        a for a in t.actions if a.name == "transfer_to_human_agents" and a.actor == "solver"
    ]
    return {
        "phone.status_before_change": score(
            int(bool(inspected)) if t.has_states() else None,
            inspected + changes[:1],
            changed=bool(changes),
        ),
        "phone.retested": score(
            int(bool(retests)) if expected and changes else None, changes[-1:] + retests
        ),
        "phone.solver_transfer_outside_reference": score(
            int(bool(transfer) and not planned) if criteria else None, transfer, listed=planned
        ),
    }


def bank(t):
    listed = set((t.reference or {}).get("required_documents") or [])
    changes = [a for a in t.actions if a.state and "account" in a.state["changed"]]
    searches = [
        a
        for a in t.actions
        if a.actor == "solver" and a.name in ("KB_search", "grep") and a.accepted
    ]
    found, prior, sets = set(), set(), set()
    additions, repeats = [], []
    timeline = []
    for a in searches:
        ids = document_ids(a.result)
        now = frozenset(ids)
        if now and now in sets:
            repeats.append(a)
        if (now - found) & listed:
            additions.append(a)
        if changes and a.end < changes[0].pos:
            prior.update(now)
        found.update(now)
        sets.add(now)
        timeline.append(
            dict(
                result=a.end,
                ranks=[i + 1 for i, x in enumerate(ids) if x in listed],
                cumulative=len(found & listed),
            )
        )
    found_count = len(found & listed)
    return {
        "bank.returned_documents": score(len(found), searches),
        "bank.listed_documents": score(len(listed) or None, []),
        "bank.listed_found": score(found_count if listed else None, searches, progress=timeline),
        "bank.document_coverage": score(found_count / len(listed) if listed else None, searches),
        "bank.before_change": score(
            len(prior & listed) / len(listed) if changes and listed else None,
            [a for a in searches if changes and a.end < changes[0].pos] + changes[:1],
        ),
        "bank.new_evidence_searches": score(len(additions) if listed else None, additions),
        "bank.duplicate_results": count(repeats),
        "bank.first_change": score(int(bool(changes)) if t.has_states() else None, changes[:1]),
    }


def describe(t):
    return {**common(t), **(bank(t) if t.row["setting"] == "bank" else phone(t))}
