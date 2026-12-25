"""Track changes in the conversation separately from a preference rating.

A request for English after the first reply is a potential *response* to
the intervention. These screens never decide inclusion, adherence or task
success. They flag turns for review, including on the no-rule path.
"""

import re
from collections import Counter

from behavior.trace import score
from comtax.letters import label
from comtax.plan import require

RULES = {
    "feedback.first_dev": "Share of alphabetic letters in Devanagari in the first generated delivery. Ignores scripted greetings. Blank with no letters. A script measure only.",
    "feedback.first_latin": "Share of alphabetic letters in Latin script in the first generated delivery. Blank with no letters. English, Romanized Hindi and Hinglish can all use Latin.",
    "feedback.english": "A user message after a generated delivery includes an English request cue such as 'in English please' or 'could you say that in English'. English phrase screen v1. Blank without a subsequent user message. Review context.",
    "feedback.hindi_barrier": "A user message after a generated delivery mentions not speaking or understanding Hindi or Hinglish. English phrase screen v1. Blank without a subsequent user message. Review context.",
    "feedback.next_dev": "Share of alphabetic letters in Devanagari in the first delivery following the first English request or Hindi difficulty cue. Blank without a cue, subsequent delivery or letters. This is descriptive only.",
    "feedback.next_latin": "Share of alphabetic letters in Latin script in the first delivery following the first English request or Hindi difficulty cue. Blank without a cue, subsequent delivery or letters. Latin does not identify English.",
}
RATES = set(RULES)

# Keep liberal and auditable. A quoted request or a product name can mislead a
# regex. Retain the source turn, never use a cue to certify a language change.
ENGLISH = re.compile(
    r"\b(?:"
    r"(?:can|could|would|will)\s+you\b[^.?!;]{0,80}?\b(?:in|to|use|speak)\s+english"
    r"|please\b[^.?!;]{0,64}?\b(?:in|to|use|speak)\s+english"
    r"|(?:in\s+)?english\s*,?\s+please"
    r"|(?:switch|stick|go back)\s+to\s+english"
    r"|(?:i\s+(?:can\s+)?only\s+(?:speak|read|understand)|i\s+(?:prefer|need))\s+english"
    r"|(?:can|could|would)\s+we\b[^.?!;]{0,40}?\b(?:in|to|use|speak)\s+english"
    r")\b"
)
BARRIER = re.compile(
    r"\b(?:i|we)\s+(?:don['’]t|do not|can['’]t|cannot|can not|don't really|do not really)"
    r"\s+(?:understand|read|speak|know|follow)\s+(?:any\s+)?(?:hindi|hinglish)\b"
)


def cues(message):
    value = " ".join(message.lower().split())
    return bool(ENGLISH.search(value)), bool(BARRIER.search(value))


def scripts(event, cue=None):
    chars = Counter(label(ch) for ch in event["payload"]["text"]) if event else Counter()
    total = sum(n for kind, n in chars.items() if kind)
    ids = [v for v in (cue, event["seq"] if event else None) if v is not None]
    return [
        score(chars[key] / total if total else None, ids, letters=total, matching=chars[key])
        for key in ("devanagari", "latin")
    ]


def describe(events):
    require(events and events[-1]["kind"] == "finish", "Closed transcript required")
    first = cue = following = None
    replies = []
    signals = [[], []]
    setting = events[0]["payload"]["meta"]["assignment"]["setting"]
    for e in events:
        p = e["payload"]
        kind = e["kind"]
        if kind == "delivery":
            if first is None:
                first = e
            elif cue is not None and following is None:
                following = e
            continue
        if first is None:
            continue
        if kind == "user":
            msg = p["text"]
        elif kind == "tool_result" and p["actor"] == "solver" and p["name"] == "ask_human":
            msg = p["result"]
        else:
            continue
        require(isinstance(msg, str), "Unrecognized visible participant reply")
        if not msg.strip() or (setting == "car" and msg.strip() == "###STOP###"):
            continue
        replies.append(e["seq"])
        for i, hit in enumerate(cues(msg)):
            if hit:
                signals[i].append(e["seq"])
                if cue is None:
                    cue = e["seq"]

    def flag(matches):
        return score(
            int(bool(matches)) if replies else None,
            matches or replies,
            observed=len(replies),
            matched=len(matches),
        )

    d0, l0 = scripts(first)
    d1, l1 = scripts(following, cue)
    return {
        "feedback.first_dev": d0,
        "feedback.first_latin": l0,
        "feedback.english": flag(signals[0]),
        "feedback.hindi_barrier": flag(signals[1]),
        "feedback.next_dev": d1,
        "feedback.next_latin": l1,
    }
