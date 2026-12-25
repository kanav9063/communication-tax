import sqlite3
import tempfile
import unittest
from pathlib import Path

from comtax.analysis import attach_metrics, compliance, paired
from comtax.audit import inspect
from comtax.derive import derive
from comtax.fixture import DRAFT, EDIT, GREET, SYSTEM, Script, call, demo, row_for, schema
from comtax.ledger import Ledger
from comtax.plan import by_id, prompt
from comtax.review import cast, census, packet
from comtax.routing import Incomplete, Reply, Session, apply_instruction, editor_input


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "events.db"
        self.log = Ledger(self.file)
        self.addCleanup(self.log.db.close)

    def open(self, arm="cap10-silent", script=None, setting="published", **kw):
        row = row_for(setting + ".haiku." + arm)
        return Session(self.log, row, script or Script(), SYSTEM, {}, **kw)

    def fixture(self, cell="published.haiku.cap10-silent"):
        return demo(self.log, row_for(cell))

    def payloads(self, aid, k):
        return [e["payload"] for e in self.log.trace(aid) if e["kind"] == k]

    def test_identity(self):
        a = row_for("published.haiku.base")
        b = row_for("revised.haiku.cap10")
        self.assertEqual((a["unit"], a["seed"]), (b["unit"], b["seed"]))
        self.assertNotEqual(a["seed"], row_for(a["cell"], 2)["seed"])
        self.assertEqual(by_id(a["run"]), a)
        for bad in [
            "published.haiku.base.0.1",
            "published.haiku.base.000.1",
            "bank.neon.base.001.2",
            "published.haiku.base.001.3",
            "published.haiku.base.1.1",
        ]:
            with self.assertRaises(ValueError):
                by_id(bad)
        with self.assertRaises(ValueError):
            Session(self.log, dict(a, task="T003"), Script(), SYSTEM, {})

    def test_controls(self):
        a = self.fixture()
        s = self.payloads(a, "request")
        solvers = [r["messages"] for r in s if r["role"] == "solver"]
        editors = [r for r in s if r["role"] == "communicator"]
        sim = [r["messages"] for r in s if r["role"] == "simulator"][0]
        self.assertTrue(all(t[0]["content"] == SYSTEM for t in solvers))
        self.assertTrue(all(not e["tools"] and len(e["messages"]) == 2 for e in editors))
        self.assertEqual(editors[0]["messages"][1]["content"], DRAFT)
        self.assertEqual(sim[-1]["content"], EDIT)
        self.assertNotIn(DRAFT, str(sim))
        self.assertNotIn("B17", str(sim))
        self.assertNotIn(EDIT, str(solvers[-1]))
        self.assertIn(DRAFT, str(solvers[-1]))
        self.assertEqual([r["role"] for r in solvers[-1]].count("tool"), 2)
        self.assertEqual(len(self.payloads(a, "delivery")), 2)
        self.assertEqual(len(self.payloads(a, "opener")), 1)
        self.assertEqual(len(set(e["call"] for e in s)), len(s))
        self.assertEqual(inspect(self.log, a)["flags"], [])

    def test_notifications(self):
        for stem in ["cap10", "plain"]:
            ids = [
                self.fixture("published.haiku." + stem + suffix)
                for suffix in ["-silent", "-told", "-sham"]
            ]

            def requests(a, role):
                return [r for r in self.payloads(a, "request") if r["role"] == role]

            self.assertEqual(
                requests(ids[0], "communicator")[0]["messages"],
                requests(ids[1], "communicator")[0]["messages"],
            )
            self.assertEqual(
                requests(ids[1], "solver")[0]["messages"], requests(ids[2], "solver")[0]["messages"]
            )
            self.assertEqual(len(requests(ids[2], "communicator")), 0)
            self.assertEqual(self.payloads(ids[2], "delivery")[0]["text"], DRAFT)
            self.assertNotEqual(
                requests(ids[0], "solver")[0]["messages"], requests(ids[1], "solver")[0]["messages"]
            )

    def test_reminder_once(self):
        seq = [dict(role="user", content="hi"), dict(role="tool", content="status")]
        for a in ["spell", "cap10", "plain", "caveman"]:
            q = prompt(a, "published")
            for _ in range(2):
                m = apply_instruction(q, "task", seq)
                self.assertEqual(m[1]["content"].count(q["reminder"]), 1)
                self.assertEqual(m[2]["content"], "status")
                self.assertEqual(seq[0]["content"], "hi")

    def test_25_100(self):
        with self.assertRaises(ValueError):
            editor_input(prompt("anth100-silent", "car"), "x", None)
        a = self.fixture("car.haiku.anth100-silent")
        editor = [m for m in self.payloads(a, "request") if m["role"] == "communicator"]
        self.assertTrue(
            editor[0]["messages"][0]["content"].startswith("Message type: intermediate.")
        )
        self.assertTrue(editor[1]["messages"][0]["content"].startswith("Message type: final."))

    def test_uneditable_sql(self):
        a = self.fixture("hil.haiku.cap10-silent")
        q = self.payloads(a, "tool_call")[-1]
        self.assertNotEqual(q["arguments"]["question"], q["dispatched"]["question"])
        self.assertEqual(q["arguments"]["instance_id"], q["dispatched"]["instance_id"])
        self.assertEqual(self.log.fetch(self.payloads(a, "artifact")[0]["sha256"]), "SELECT 1")
        self.assertEqual(inspect(self.log, a)["status"], "complete")
        with self.assertRaises(ValueError):
            with self.open("base") as s:
                s.tool("id", "lookup", {"field": "x"}, lambda *a: "unused", question_field="field")

    def test_repeat_and_duplicate_tool(self):
        seen = []
        with self.assertRaises(ValueError):
            with self.open("base") as s:
                for _ in range(2):
                    s.tool("id", "test", {}, lambda *a: seen.append(1))
        self.assertEqual(seen, [1])
        self.assertEqual(inspect(self.log, s.aid)["status"], "failure")

    def test_mixed_reply(self):
        reply = Reply(
            "private prose",
            {"ok": True},
            {"input": 1, "output": 2},
            "tool_calls",
            [call("id", "lookup", n=7)],
            version="test",
        )
        with self.open(script=Script(solver=[reply])) as s:
            s.user("Hi")
            s.act(s.solve([schema("lookup")]), lambda *a: 2)
            s.grade(0, native="test", details={"missing": True}, reason="done")
            self.assertNotIn("private prose", str(s.recipient))
            self.assertIn("private prose", str(s.solver))
        report = inspect(self.log, s.aid)
        self.assertIn("tool_with_prose", report["flags"])
        self.assertIsNone(report["communication"]["every"])

    def test_user_tools_are_private(self):
        with self.open(
            "base", Script(simulator=[[call("u", "phone", state="client")], "Done."], solver=["OK"])
        ) as s:
            s.greeting(GREET)
            turn = s.simulate("role", [schema("phone")])
            s.act(turn, lambda *x: "private signal", actor="user")
            s.user(s.simulate("role").text)
            s.deliver("m", s.solve().text)
            s.grade(1, native="fixture", details={"ok": True}, reason="stop")
            self.assertNotIn("private signal", str(s.solver))
            self.assertIn("private signal", str(s.recipient))
        self.assertEqual(inspect(self.log, s.aid)["status"], "complete")

    def test_leak_detected(self):
        with self.open("literal", Script(solver=["Hello"])) as s:
            s.user("Hi")
            s.solver[-1]["content"] = "Hidden fact"
            s.deliver("e", s.solve().text)
            s.grade(1, native="test", details={"ok": True}, reason="end")
        self.assertEqual(inspect(self.log, s.aid)["status"], "quarantined")

    def test_altered_simulator_detected(self):
        with self.open("base", Script(solver=["Hello"], simulator=["ok"])) as s:
            s.user("Hi")
            s.deliver("e", s.solve().text)
            s.recipient[-1]["content"] = "Wrong"
            s.user(s.simulate("role").text)
            s.grade(1, native="test", details={"ok": True}, reason="end")
        self.assertEqual(inspect(self.log, s.aid)["status"], "quarantined")

    def test_quarantine_substituted_reply(self):
        with self.open("base", Script(solver=["A"])) as s:
            s.user("Hi")
            s.solve()
            s.deliver("e", "B")
            s.grade(1, native="test", details={"ok": True}, reason="end")
        self.assertEqual(inspect(self.log, s.aid)["status"], "quarantined")

    def test_no_editor_fallback(self):
        bad = Reply("", {"stop": "length"}, {"input": 1, "output": 1}, "length")
        with self.assertRaises(Incomplete):
            with self.open(script=Script(solver=[DRAFT], communicator=[bad])) as s:
                s.user("Help")
                s.deliver("x", s.solve().text)
        self.assertEqual(self.payloads(s.aid, "delivery"), [])
        self.assertEqual(inspect(self.log, s.aid)["status"], "failure")
        self.assertEqual(len(self.payloads(s.aid, "response")), 2)
        with self.assertRaises(ValueError):
            self.open(attempt=2)

    def test_failed_retries(self):
        with self.assertRaises(TimeoutError):
            with self.open(script=Script(solver=[TimeoutError("network")])) as s:
                s.user("Hi")
                s.solve()
        new = demo(self.log, s.row, attempt=2, retry_reason="connect timeout")
        self.assertEqual(inspect(self.log, s.aid)["status"], "failure")
        self.assertEqual(inspect(self.log, new)["status"], "complete")
        with self.assertRaises(ValueError):
            demo(self.log, s.row, attempt=3, retry_reason="retry")
        rep = census(self.log, [s.row["run"]], lane="fixture")
        self.assertEqual(rep["status"]["complete"], 1)
        self.assertEqual(rep["attempts"]["failure"], 1)
        self.assertFalse(rep["review_complete"])

    def test_no_false_solution_credit(self):
        for task in ("pro", "verified", "opening", "sql"):
            a = self.fixture(task + ".haiku.base")
            b = self.fixture(task + ".haiku.cap10-silent")
            self.assertEqual(inspect(self.log, b)["outcome"], None)
            self.assertEqual(inspect(self.log, b)["calls"], {"communicator": 1})
            self.assertEqual(inspect(self.log, a)["outcome"], 1)
            with self.assertRaises(ValueError):
                derive(
                    self.log, row_for(task + ".haiku.literal-silent"), Script(), {}, parent_aid=b
                )
        a = demo(self.log, row_for("sql.gemma.base"), empty=True)
        b = self.fixture("sql.gemma.cap10-silent")
        self.assertEqual(inspect(self.log, b)["calls"], {})
        self.assertIsNone(inspect(self.log, b)["communication"]["every"])

    def test_no_study(self):
        with self.assertRaises(ValueError):
            self.open(lane="study")
        with self.assertRaises(ValueError):
            Session(
                self.log,
                row_for("published.haiku.base"),
                Script(),
                SYSTEM,
                {"approval_id": "x", "release_receipt": 1},
                lane="study",
            )
        self.assertEqual(self.log.attempts(), [])

    def test_annotation(self):
        aid = self.fixture("published.haiku.hinglish-silent")
        head = self.log.trace(aid)[-1]["hash"]
        first = attach_metrics(self.log, aid)
        self.assertEqual(first, attach_metrics(self.log, aid))
        p = packet(self.log, aid, "hinglish")
        self.assertNotIn("haiku", str(p))
        self.assertNotIn(DRAFT, str(p))
        seq = next(m["seq"] for m in p["messages"] if m["who"] == "assistant" and m["text"] == EDIT)

        def rate(value, version="1", ticket=p["ticket"]):
            return cast(
                self.log,
                aid,
                "hinglish",
                value,
                [seq],
                "human/fixture",
                "Only English.",
                version,
                ticket,
            )

        with self.assertRaises(ValueError):
            rate(7)
        with self.assertRaises(ValueError):
            rate(1, ticket="wrong")
        rate(1)
        with self.assertRaises(sqlite3.IntegrityError):
            rate(0)
        rate(1, version="2")
        self.assertEqual(len(self.log.scores(aid)), 5)
        self.assertEqual(self.log.trace(aid)[-1]["hash"], head)

    def test_task_grouping(self):
        x = {("a", 1): 0, ("a", 2): 0, ("b", 1): 1, ("b", 2): 1}
        y = {("a", 1): 1, ("a", 2): 1, ("b", 1): 0, ("b", 2): 1}
        d = paired(x, y, replicates=200)
        self.assertEqual((d["tasks"], d["delta"], d["pairs"]), (2, 25.0, 4))
        y.pop(("b", 2))
        self.assertEqual(paired(x, y, 200)["pairs"], 2)
        self.assertIsNone(compliance([])["fraction"])
        self.assertEqual(compliance(["a b\nc", "नमस्ते मित्र", ""])["within"], 2)

    def test_review_required(self):
        aid = self.fixture("published.haiku.base")
        key = "published.haiku.base.001.1"
        extra = "published.haiku.base.001.2"
        self.assertFalse(census(self.log, [key], "fixture")["review_complete"])
        cast(self.log, aid, "integrity", 1, [2], "human/fixture", "Read the case")
        self.assertTrue(census(self.log, [key], "fixture")["review_complete"])
        self.assertFalse(census(self.log, [key, extra], "fixture")["review_complete"])
