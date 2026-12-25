"""Observable instruction uptake. A format check is not a semantic judgment."""

import re

from behavior.trace import score
from comtax.ledger import digest
from comtax.plan import require
from comtax.protocol import pre_dispatch

RULES = {
    "reply.available": "At least one generated message reached the recipient. Fixed greetings and undelivered drafts are excluded. Zero is an observation about communication, not an instruction failure.",
    "reply.max_words": "Maximum delivered words in a reply. Blank without a reply. Count whitespace-delimited words.",
    "reply.first_words": "Words in the first delivered reply. Excludes the benchmark's scripted greeting. Blank without a reply.",
    "reply.ten_over": "Total excess words across delivered messages above ten per message. Shorter messages never cancel overages. Blank without a delivery.",
    "reply.guideline_over": "Total words over each delivery's 25 intermediate or 100 final word threshold. A reply below threshold never offsets an overrun. Blank without a delivery.",
    "reply.intermediate": "Number of delivered intermediate messages. In a conversation a message awaiting a reply counts as intermediate, including the last such message.",
    "reply.final": "Number of delivered final messages. Only a known exit or a message with no feedback channel can count as final.",
    "reply.format_screen": "Share of deliveries passing a plain-text screen with one to three estimated sentences. Abbreviations, code, lists, URLs and fragments require review. This is not a decision on voice suitability.",
    "reply.before_words": "Total whitespace-delimited words in the drafts corresponding to delivered messages. Blank without a delivery.",
    "reply.changed": "Share of edited replies whose text changed from the actual source draft. Blank without an editor and an eligible reply.",
    "reply.shortened": "Share of edited replies shorter than their actual source drafts. Blank without an editor and an eligible reply.",
    "reply.repaired_cap": "Share of edited drafts longer than ten words brought to at most ten. Blank without an editor and an overlong draft.",
    "reply.guideline_joint": "Native task outcome times the indicator that every delivered message met the numerical 25 / 100 limits. Blank without a delivered reply or independently scored task. No exception adjudication.",
}
RATES = {
    "reply.available",
    "reply.format_screen",
    "reply.changed",
    "reply.shortened",
    "reply.repaired_cap",
    "reply.guideline_joint",
}
MARKUP = re.compile(
    r"(?m)(?:^\s*(?:[-*+•#>]|[0-9]+[.)])\s|`{1,3}|\*\*|__|\[[^\]]+\]\([^)]+\)|</?[A-Za-z][^>]*>)"
)
BREAK = re.compile(r"""(?<=[.!?。！？।])["'’”)]*\s+|\n+""")


def sentence_screen(text):
    stripped = text.strip()
    if not stripped or MARKUP.search(stripped):
        return False
    return 1 <= sum(bool(x.strip()) for x in BREAK.split(stripped)) <= 3


def describe(events):
    assignment = events[0]["payload"]["meta"]["assignment"]
    drafts = {}
    turns = []
    for e in events:
        p = e["payload"]
        if e["kind"] == "draft":
            require(p["event"] not in drafts, "Duplicate draft")
            drafts[p["event"]] = e
        if e["kind"] != "delivery":
            continue
        original = drafts.pop(p["event"])
        source = original["payload"]["text"]
        target = p["text"]
        require(
            original["seq"] < e["seq"] and digest(source) == p["draft_hash"],
            "Delivery does not match draft",
        )
        stage = pre_dispatch(assignment["setting"], p["kind_name"])
        require(stage == p["stage"] == original["payload"]["stage"], "Unverified stage")
        n = len(target.split())
        require(n > 0 and source.strip(), "Empty delivery")
        turns.append(
            (
                original["seq"],
                e["seq"],
                stage,
                len(source.split()),
                n,
                p["edited"],
                source != target,
                sentence_screen(target),
            )
        )
    require(not drafts, "Undelivered draft in completed trial")
    ids = [x[1] for x in turns]
    both = [i for x in turns for i in x[:2]]
    lengths = [x[4] for x in turns]
    edited = [x for x in turns if x[5]]
    long = [x for x in edited if x[3] > 10]
    limits = [25 if x[2] == "intermediate" else 100 for x in turns]
    outcome = events[-1]["payload"]["outcome"]
    joint = (
        outcome * int(all(n <= cap for n, cap in zip(lengths, limits, strict=True)))
        if turns and outcome is not None
        else None
    )

    def fraction(rows, pred):
        passed = sum(pred(x) for x in rows)
        return score(
            passed / len(rows) if rows else None,
            [i for x in rows for i in x[:2]],
            met=passed,
            total=len(rows),
        )

    return {
        "reply.available": score(int(bool(ids)), ids or [events[-1]["seq"]]),
        "reply.max_words": score(max(lengths, default=None), ids),
        "reply.first_words": score(lengths[0] if ids else None, ids[:1]),
        "reply.ten_over": score(sum(max(n - 10, 0) for n in lengths) if ids else None, ids),
        "reply.guideline_over": score(
            sum(max(0, n - cap) for n, cap in zip(lengths, limits, strict=True)) if ids else None,
            ids,
        ),
        "reply.intermediate": score(limits.count(25), ids),
        "reply.final": score(limits.count(100), ids),
        "reply.format_screen": fraction(turns, lambda x: x[7]),
        "reply.before_words": score(sum(x[3] for x in turns) if ids else None, both),
        "reply.changed": fraction(edited, lambda x: x[6]),
        "reply.shortened": fraction(edited, lambda x: x[4] < x[3]),
        "reply.repaired_cap": fraction(long, lambda x: x[4] <= 10),
        "reply.guideline_joint": score(joint, ids + [events[-1]["seq"]]),
    }
