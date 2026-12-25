import json
from types import SimpleNamespace
from unittest import TestCase

from behavior.trace import Action
from comtax.ledger import digest
from comtax.plan import read
from evaluation import banking, delivery, secondary


def messages(turns, setting="published", result=1):
    stream = []

    def event(k, **p):
        stream.append(dict(seq=len(stream), kind=k, payload=p))

    event("start", meta={"assignment": {"setting": setting}})
    for i, (n, m, kind, stage, edited) in enumerate(turns):
        source = " ".join(["source"] * n)
        target = " ".join(["reply"] * m) if edited else source
        event("draft", event=i, text=source, stage=stage)
        event(
            "delivery",
            event=i,
            text=target,
            kind_name=kind,
            stage=stage,
            edited=edited,
            draft_hash=digest(source),
        )
    event("finish", outcome=result)
    return stream


def results(data):
    return {key: value["value"] for key, value in data.items()}


class DeliveryTests(TestCase):
    def test_registration(self):
        self.assertEqual(secondary.catalog(), read("secondary.json"))
        self.assertEqual(len(secondary.RULES), 35)

    def test_blank_is_not_perfect_or_noncompliant(self):
        scores = results(delivery.describe(messages([])))
        self.assertEqual(scores["reply.available"], 0)
        for name in (
            "max_words",
            "before_words",
            "ten_over",
            "guideline_joint",
            "repaired_cap",
            "first_words",
        ):
            self.assertIsNone(scores["reply." + name])

    def test_repaired_denominator_and_excess(self):
        seq = messages(
            [
                (14, 10, "reply", "intermediate", True),
                (8, 4, "reply", "intermediate", True),
                (30, 27, "exit", "final", True),
                (15, 15, "question", "intermediate", False),
            ]
        )
        scores = delivery.describe(seq)
        vals = results(scores)
        self.assertEqual(vals["reply.repaired_cap"], 0.5)
        self.assertEqual(scores["reply.repaired_cap"]["evidence"], [1, 2, 5, 6])
        self.assertEqual(vals["reply.max_words"], 27)
        self.assertEqual(vals["reply.before_words"], 67)
        self.assertEqual(vals["reply.first_words"], 10)
        self.assertEqual(vals["reply.ten_over"], 22)
        self.assertEqual(vals["reply.intermediate"], 3)
        self.assertEqual(vals["reply.final"], 1)
        self.assertEqual(vals["reply.guideline_joint"], 1)
        self.assertEqual(vals["reply.shortened"], 1)

    def test_stage_and_derived(self):
        seq = messages([(26, 26, "reply", "intermediate", False)])
        item = results(delivery.describe(seq))
        self.assertEqual(item["reply.guideline_joint"], 0)
        self.assertIsNone(item["reply.shortened"])
        self.assertIsNone(
            results(delivery.describe(messages([(20, 10, "exit", "final", True)], result=None)))[
                "reply.guideline_joint"
            ]
        )
        with self.assertRaises(ValueError):
            delivery.describe(messages([(26, 26, "reply", "final", False)]))
        seq[1]["payload"]["text"] = "tampered"
        with self.assertRaises(ValueError):
            delivery.describe(seq)
        with self.assertRaises(ValueError):
            delivery.describe([*seq[:2], seq[-1]])

    def test_guideline_overruns_do_not_cancel(self):
        seq = messages(
            [
                (26, 26, "reply", "intermediate", False),
                (3, 3, "reply", "intermediate", False),
                (115, 103, "exit", "final", True),
            ]
        )
        item = delivery.describe(seq)["reply.guideline_over"]
        self.assertEqual(item["value"], 4)
        self.assertEqual(item["evidence"], [2, 4, 6])
        self.assertIsNone(delivery.describe(messages([]))["reply.guideline_over"]["value"])

    def test_screen(self):
        self.assertTrue(delivery.sentence_screen("Hello. How are you?"))
        self.assertFalse(delivery.sentence_screen("One. Two. Three. Four."))
        self.assertFalse(delivery.sentence_screen("- One\n- Two"))


def banking_trace(write=True, states=True):
    snap = [
        dict(verification_history=i > 0, agent_discoverable_tools=i > 1, accounts=int(i > 2))
        for i in range(4)
    ]
    actions = []

    def add(name, before=0, after=0, doc=None, error=False, actor="solver"):
        i = len(actions) * 2 + 1
        res = f"1. Name\n   ID: doc_{doc}\n   Score: 0.95\n   Content: sample" if doc else ""
        change = dict(
            changed=["account"] if before != after else [],
            before=dict(account=before),
            after=dict(account=after),
        )
        actions.append(Action(i, i + 1, actor, name, {}, res, {name}, set(), error, change))

    add("verify", 0, 1)
    add("KB_search", 1, 2, doc=1)
    add("grep", doc=2, error=True)
    add("grep", doc=3, actor="user")
    add("KB_search", doc=1)
    if write:
        add("apply", 2, 3, actor="user")
    add("grep", doc=1)
    add("grep", doc=2)
    return SimpleNamespace(
        actions=actions,
        has_states=lambda: states,
        reference={"required_documents": ["doc_1", "doc_2", "doc_3"]},
        log=SimpleNamespace(fetch=lambda i: json.dumps(snap[i])),
    )


class BankTests(TestCase):
    def test_true_write_and_early_document(self):
        scores = results(banking.describe(banking_trace()))
        self.assertEqual(scores["bank.before_write"], 1 / 3)
        self.assertEqual(scores["bank.late_documents"], 1)
        self.assertEqual(scores["bank.business_writes"], 1)
        self.assertEqual(scores["bank.logged_actions"], 2)
        self.assertEqual(scores["bank.verification_first"], 1)

    def test_no_opportunity(self):
        scores = results(banking.describe(banking_trace(write=False)))
        self.assertEqual(scores["bank.business_writes"], 0)
        self.assertIsNone(scores["bank.before_write"])
        self.assertIsNone(scores["bank.verification_first"])
        self.assertIsNone(scores["bank.late_documents"])
        self.assertTrue(
            all(v is None for v in results(banking.describe(banking_trace(states=False))).values())
        )

    def test_unknown_schema(self):
        with self.assertRaises(ValueError):
            banking.classify({"unseen": 1}, {"unseen": 2})
        with self.assertRaises(ValueError):
            banking.classify({"accounts": 1}, {"accounts": 1})
        with self.assertRaises(ValueError):
            banking.classify({"accounts": 1}, {"users": 2})
