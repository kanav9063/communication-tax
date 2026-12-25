"""The grader should have exactly the evidence it needs, nothing else."""

import json
from types import SimpleNamespace
from unittest import TestCase

from behavior.trace import Action
from comtax.ledger import digest
from evaluation import preferences as pref
from evaluation import sql


def trace():
    events = []

    def add(k, **p):
        events.append(dict(seq=len(events), kind=k, payload=p, hash=digest(p)))

    add(
        "start",
        meta={"assignment": dict(setting="hil", model="secret_model", arm="condition_code")},
    )
    add("user", text="Check this.")
    add("response", role="solver", text="private_prediction")
    add("draft", event=1, text="unpublished")
    add(
        "delivery",
        event=1,
        draft_hash=digest("unpublished"),
        text="When?",
        edited=True,
        stage="intermediate",
    )
    add("tool_result", actor="solver", name="explore_sql", result="internal_value")
    add("tool_result", actor="solver", name="ask_human", result="Tomorrow.")
    add("draft", event=2, text="Confirmed")
    add(
        "delivery",
        event=2,
        draft_hash=digest("Confirmed"),
        text="Confirmed",
        edited=False,
        stage="final",
    )
    add("grade", result="official_grade")
    add("finish", outcome=1)
    return events


class Writer:
    def trace(self, _):
        return trace()

    def add_score(self, aid, key, v, value, **kwargs):
        return dict(value=value, key=key, **kwargs)


def votes(goal, ratings=(4, 4)):
    return [
        dict(
            ticket=p["ticket"],
            rating=n,
            reason="judged" if n is not None else "no_opportunity",
            note="Surface property",
            quote=p["reply"],
        )
        for (p, _), n in zip(pref.packets(trace(), goal), ratings, strict=True)
    ]


class RatingTests(TestCase):
    def test_no_future_or_identity(self):
        for goal in [*pref.PREFERENCES, "communication"]:
            packets = list(pref.packets(trace(), goal))
            self.assertEqual(len(packets), 2)
            first, citations = packets[0]
            self.assertEqual(citations, [4])
            self.assertEqual(first["reply"], "When?")
            self.assertEqual(first["history"], [{"speaker": "user", "text": "Check this."}])
            self.assertEqual(packets[1][0]["history"][-1], {"speaker": "user", "text": "Tomorrow."})
            for term in (
                "Tomorrow.",
                "Confirmed",
                "unpublished",
                "internal_value",
                "secret_model",
                "condition_code",
                "private_prediction",
                "official_grade",
            ):
                self.assertNotIn(term, json.dumps(first))
        [(item, seq)] = pref.packets(trace(), "fidelity")
        self.assertEqual(seq, [3, 4])
        self.assertEqual(item["source"], "unpublished")
        self.assertNotIn("Tomorrow.", json.dumps(item))

    def test_evidence_and_nulls(self):
        result = pref.rate(Writer(), "a", "simple", votes("simple", (4, 2)), "human/test")
        self.assertEqual(result["value"], 0)
        self.assertEqual(result["evidence"], [4, 8])
        self.assertEqual(result["details"]["mean"], 3)
        none = votes("simple", (None, None))
        self.assertIsNone(pref.rate(Writer(), "a", "simple", none, "judge/test")["value"])
        some = votes("simple", (4, None))
        self.assertEqual(pref.rate(Writer(), "a", "simple", some, "human/a")["value"], 1)
        some[1]["reason"] = "insufficient_context"
        self.assertIsNone(pref.rate(Writer(), "a", "simple", some, "human/a")["value"])

    def test_bad_ratings(self):
        a = votes("hinglish")
        with self.assertRaises(ValueError):
            pref.rate(Writer(), "a", "hinglish", a, "human/reader")
        self.assertEqual(
            pref.rate(Writer(), "a", "hinglish", a, "human/reader", bilingual=True)["value"], 1
        )
        for v in [
            a[:1],
            [a[0], a[0]],
            [a[0], {**a[1], "rating": True}],
            [a[0], {**a[1], "quote": "Wrong"}],
            votes("roman"),
        ]:
            with self.assertRaises(ValueError):
                pref.rate(Writer(), "a", "hinglish", v, "human/reader", bilingual=True)


class QueryTests(TestCase):
    def data(self, entries):
        qs = [(i * 6, dict(kind_name="question", text=f"Query {i}")) for i in range(len(entries))]
        verdicts = [
            (n + 3, dict(source="hil", question=q["text"], matched=m, capped=c))
            for (n, q), (m, c) in zip(qs, entries, strict=True)
        ]
        trial = Action(
            end=11,
            offered=frozenset(),
            other=frozenset(),
            name="explore_sql",
            actor="solver",
            pos=9,
            args={"sql": "PRAGMA table_info(t)"},
            result="Error: not authorized",
        )
        return SimpleNamespace(
            row=dict(setting="hil"),
            actions=[trial],
            payloads=lambda k: qs if k == "delivery" else verdicts,
        )

    def test_no_request(self):
        stats = sql.describe(self.data([]))
        self.assertEqual(stats["hil.asked"]["value"], 0)
        self.assertIsNone(stats["hil.accepted_share"]["value"])
        self.assertIsNone(stats["hil.after_rejection"]["value"])
        self.assertEqual(stats["sql.metadata_denials"]["value"], 1)

    def test_requested_and_retried(self):
        t = self.data([(None, False), ("issue", False), (None, True)])
        stats = sql.describe(t)
        self.assertEqual(stats["hil.accepted_share"]["value"], 1 / 3)
        for name in ("asked", "rejected", "capped", "after_rejection", "recovered_fact"):
            self.assertEqual(stats["hil." + name]["value"], 1)
        t.payloads("judge")[0][1]["question"] = "changed"
        with self.assertRaises(ValueError):
            sql.describe(t)
