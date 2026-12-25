"""Separate the upstream KB_search footer for OFFLINE comparisons only.

The solver, the live relay and the immutable journal always get the original
value. Never replace a number inside a document, a user message or a draft.
"""

import re

from .plan import require

CLOCK = re.compile(
    r"\n\n\[Timing: retrieval=([0-9]+)ms(?:, reranking=([0-9]+)ms)?, total=([0-9]+)ms\]\Z"
)


def search_text(value):
    match = CLOCK.search(value)
    require(match and match.start() > 0, "Unrecognized KB_search timing format")
    return value[: match.start()], match[0]


def same_documents(before, after, tool_ids):
    """Only a prior scripted run may opt into this narrowly defined comparison."""
    from copy import deepcopy

    a, b = deepcopy(before), deepcopy(after)
    if (
        not tool_ids
        or not isinstance(a.get("messages"), list)
        or not isinstance(b.get("messages"), list)
    ):
        return False
    for body in (a, b):
        for item in body["messages"]:
            if item.get("role") == "tool" and item.get("tool_call_id") in tool_ids:
                item["content"] = search_text(item["content"])[0]
    return a == b
