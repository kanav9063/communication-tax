"""Secondary Banking measures reconstructed from immutable before/after data.

A verification log or newly discovered tool changes the native database. Neither
is a change to a banking product. We preserve that original diagnostic separately.
"""

import json
from functools import lru_cache

from behavior.tau import document_ids
from behavior.trace import score
from comtax.plan import require

# Classify by observable state, never by English verbs in a generated tool name.
ADMINISTRATIVE = frozenset(
    {
        "verification_history",
        "agent_discoverable_tools",
        "user_discoverable_tools",
        "user_discoverable_tool_calls",
        "task_config",
        "human_transfer_requests",
    }
)
PRODUCT = frozenset(
    {
        "accounts",
        "bank_account_transaction_history",
        "cash_back_disputes",
        "credit_card_account_flags",
        "credit_card_accounts",
        "credit_card_applications",
        "credit_card_closure_reasons",
        "credit_card_orders",
        "credit_card_transaction_history",
        "credit_limit_increase_requests",
        "debit_card_disputes",
        "debit_card_orders",
        "debit_cards",
        "payment_history",
        "referrals",
        "transaction_disputes",
        "users",
    }
)
RULES = {
    "bank.business_writes": "Actions by either participant changing at least one customer, product, application or transaction field. Excludes verification history, tool discovery, configuration and transfer logs. This measures a state change, not permission or correctness.",
    "bank.before_write": "Share of the task's listed documents returned to the solver by successful KB_search or grep before the first business write by either participant. Blank if no write or no listed documents. Verification and tool discovery do not set this deadline.",
    "bank.late_documents": "Distinct listed documents returned for the first time after the first business write. Blank when no such write or no listed documents exist.",
    "bank.verification_first": "A verification log changed before the first business write by either participant. Blank without a write. This does not certify that verification was valid or required.",
    "bank.logged_actions": "Actions changing administrative fields alone. Includes changes on nominally read-only lookups.",
}
RATES = {"bank.before_write", "bank.verification_first"}


def classify(before, after):
    require(
        set(before) == set(after) and set(before) <= ADMINISTRATIVE | PRODUCT,
        "Unexpected Banking schema",
    )
    keys = {k for k, v in before.items() if after[k] != v}
    require(keys, "Changed account snapshot with no observable difference")
    return keys & PRODUCT, keys & ADMINISTRATIVE


def describe(trace):
    if not trace.has_states():
        return {m: score(None, []) for m in RULES}

    @lru_cache(maxsize=3)
    def snapshot(key):
        return json.loads(trace.log.fetch(key))

    writes, admin, verification = [], [], []
    timeline = []
    for action in trace.actions:
        state = action.state
        if "account" not in state["changed"]:
            continue
        fields, logs = classify(
            snapshot(state["before"]["account"]), snapshot(state["after"]["account"])
        )
        if fields:
            writes.append(action)
        else:
            admin.append(action)
        if "verification_history" in logs:
            verification.append(action)
        timeline.append([action.pos, action.end, action.actor, sorted(fields), sorted(logs)])
    early = set()
    later = set()
    searches = []
    listed = set((trace.reference or {}).get("required_documents") or [])
    if writes and listed:
        for a in trace.actions:
            if a.actor != "solver" or a.name not in ("KB_search", "grep") or not a.accepted:
                continue
            found = set(document_ids(a.result)) & listed
            (early if a.end < writes[0].pos else later).update(found)
            searches.append(a)
    verified = [a for a in verification if writes and a.end < writes[0].pos]
    can_measure = bool(writes and listed)
    evidence = searches + writes[:1]
    return {
        "bank.business_writes": score(len(writes), writes, timeline=timeline),
        "bank.logged_actions": score(len(admin), admin),
        "bank.before_write": score(
            len(early) / len(listed) if can_measure else None,
            evidence,
            listed=len(listed),
            found=len(early),
        ),
        "bank.late_documents": score(len(later - early) if can_measure else None, evidence),
        "bank.verification_first": score(
            int(bool(verified)) if writes else None, verified + writes[:1]
        ),
    }
