"""A judge's invalid label is not an answer from a simulated user."""

import json
from unittest import TestCase
from unittest.mock import Mock

from comtax.plan import STUDY
from ops.clarification_stop import UNKNOWN_BLOCKER, verify_clarification_stop


def decision(text):
    model = STUDY["simulator"]["endpoint"]
    shared = dict(model=model, call=2, role="grader")
    req = dict(
        **shared,
        messages=[dict(role="user", content="BLOCKER: date_key\\nWhich year?")],
        body=dict(provider="claude"),
    )
    raw = dict(
        model=model,
        role="assistant",
        content=[dict(type="text", text=text)],
        stop_reason="end_turn",
        usage=dict(input_tokens=20, output_tokens=3),
    )
    response = dict(
        **shared,
        text=text,
        tools=[],
        stop="end_turn",
        raw=raw,
        usage=dict(input=20, output=3, cache_read=0, cache_write=0),
    )
    return [
        dict(kind="artifact", payload=dict(label="task_reference", sha256="a" * 64)),
        dict(
            kind="tool_call",
            payload=dict(
                tool_id="ask1",
                actor="solver",
                name="ask_human",
                dispatched={"question": "Which year?"},
            ),
        ),
        dict(kind="request", payload=req),
        dict(kind="response", payload=response),
        dict(
            kind="failure",
            payload=dict(
                code="ValueError",
                message="Judge selected a nonexistent blocker",
                phase="environment",
                tool_id="ask1",
                retryable=False,
            ),
        ),
    ]


class ClarificationStopTest(TestCase):
    def setUp(self):
        self.book = Mock()
        self.book.fetch.return_value = json.dumps(
            dict(judge_only=[dict(id="date_key", resolution="2023")])
        )
        self.row = {"setting": "hil"}
        self.events = decision('{"blocker_key":"dates_key"}')

    def test_reproduces_unknown_without_repair(self):
        self.assertEqual(
            verify_clarification_stop(self.events, self.row, self.book, self.book), UNKNOWN_BLOCKER
        )
        for text in ('{"blocker_key":"date_key"}', '{"blocker_key": null}', "{}", "bad"):
            self.assertRaises(
                ValueError,
                verify_clarification_stop,
                decision(text),
                self.row,
                self.book,
                self.book,
            )

    def test_requires_exact_sources(self):
        self.assertRaises(
            ValueError, verify_clarification_stop, self.events, self.row, self.book, Mock()
        )
        self.assertRaises(
            ValueError,
            verify_clarification_stop,
            self.events,
            {"setting": "sql"},
            self.book,
            self.book,
        )
        self.events[-2]["payload"]["text"] = "{}"
        self.assertRaises(
            ValueError, verify_clarification_stop, self.events, self.row, self.book, self.book
        )
