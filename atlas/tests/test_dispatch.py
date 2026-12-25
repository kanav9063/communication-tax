import io
import tempfile
import unittest
from pathlib import Path

from comtax.banking import same_documents, search_text
from comtax.dispatch import endpoints, job_for, validate_job
from comtax.fixture import row_for
from comtax.ledger import Ledger, digest
from comtax.plan import MODELS, STUDY, prompt
from comtax.relay import Mirror, receive, send
from comtax.routing import Session
from comtax.scripted_wire import Offline
from comtax.vertex import ProviderFailure, Transport


class Dispatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Ledger(Path(self.tmp.name) / "x")
        self.addCleanup(self.log.db.close)
        self.row = row_for("published.gemma.cap10-silent")
        self.job = job_for(self.row["run"], "fixture", {})
        self.client = Offline({"solver": ["Check the account."]})
        self.client.role = "solver"
        self.model = MODELS["gemma"]["endpoint"]

    def mirror(self):
        return Mirror(self.job, self.client, {self.model: 1})

    def commit(self, system="Task", rule=None, store=True):
        job = self.job
        t = Transport(self.client)
        m = dict(runtime_hash=job["runtime"], pinned_problem=job["task"], loaded=job["task"])
        s = Session(self.log, self.row, t, system, m, lane="fixture")
        s.user("Hello")
        messages = [dict(role="system", content=rule or system), dict(role="user", content="Hello")]
        doc = t.prepare("solver", self.model, messages, [])
        if store:
            s.emit(
                "request",
                role="solver",
                model=self.model,
                messages=messages,
                tools=[],
                body=doc,
                call=s.aid + "/c1",
            )
        return dict(kind="ready", sequence=1, request=digest(t.pending[1]), model=self.model)

    def test_limits_and_lane(self):
        for budget in ({}, {self.model: 0}, {"unexpected": 1}, {self.model: True}):
            with self.assertRaises(ValueError):
                Mirror(self.job, self.client, budget)
        for lane in ("study", "pilot", "archive"):
            with self.assertRaises(ValueError):
                job_for(self.row["run"], lane, {})
        for x in ("task", "runtime", "plan"):
            with self.assertRaises(ValueError):
                validate_job({**self.job, x: "x"})
        with self.assertRaises(ValueError):
            job_for(self.row["run"], "fixture", {}, parent="other")

    def test_derived_only(self):
        child = row_for("verified.gemma.cap10-silent")
        with self.assertRaises(ValueError):
            job_for(child["run"], "fixture", {})
        self.assertEqual({self.model}, endpoints(child))
        base = "fixture:" + child["parent"] + ":1"
        job = job_for(child["run"], "fixture", {}, parent=base)
        self.assertEqual(validate_job(job), child)

    def test_missing_request_refused(self):
        frame = self.commit(store=False)
        with self.assertRaisesRegex(ValueError, "committed"):
            self.mirror().process(self.log, frame)
        self.assertEqual(len(self.client.scripts["solver"]), 1)

    def test_misrouted_system(self):
        with self.assertRaisesRegex(ValueError, "Solver rule"):
            self.mirror().process(self.log, self.commit(rule="Task\n\nUse ten words."))
        self.assertEqual(len(self.client.scripts["solver"]), 1)

    def test_transport_drift(self):
        frame = self.commit()
        for patch in (
            {"request": "bad"},
            {"sequence": 2},
            {"model": STUDY["simulator"]["endpoint"]},
        ):
            with self.assertRaises(ValueError):
                self.mirror().process(self.log, frame | patch)
        self.assertEqual(len(self.client.scripts["solver"]), 1)

    def test_no_double_send(self):
        guard = self.mirror()
        send_frame = self.commit()
        self.assertEqual(guard.process(self.log, send_frame)["kind"], "response")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            guard.process(self.log, send_frame)
        self.assertEqual(guard.used[self.model], 1)

    def test_error_forwarding(self):
        self.client.scripts["solver"] = [ProviderFailure("Busy", status=429)]
        r = self.mirror().process(self.log, self.commit())
        self.assertTrue(r["error"]["retryable"])
        self.assertEqual(r["error"]["status"], 429)

    def test_frames(self):
        f = io.BytesIO()
        send(f, {"a": "\nनमस्ते"})
        f.seek(0)
        self.assertEqual(receive(f), {"a": "\nनमस्ते"})
        for value in (b"", b"{}", b"[]\n", b'{"a":1,"a":2}\n'):
            with self.assertRaises(ValueError):
                receive(io.BytesIO(value))

    def test_checked_suffix(self):
        guard = self.mirror()
        self.commit()
        history = self.log.trace(guard.aid)
        self.assertEqual(history[1:], self.log.since(guard.aid, 1, history[0]["hash"]))
        with self.assertRaises(ValueError):
            self.log.since(guard.aid, 1, "2" * 64)

    def test_only_known_timing_differences(self):
        a = "Policy time 10ms.\n\n[Timing: retrieval=1ms, reranking=0ms, total=1ms]"
        b = "Policy time 10ms.\n\n[Timing: retrieval=10ms, total=10ms]"

        def body(value, role="tool"):
            return {"messages": [{"role": role, "tool_call_id": "x", "content": value}]}

        self.assertTrue(same_documents(body(a), body(b), {"x"}))
        self.assertFalse(same_documents(body(a), body(b.replace("10ms", "20ms")), {"x"}))
        self.assertFalse(same_documents(body(a), body(b), {"z"}))
        self.assertFalse(same_documents(body(a, "user"), body(b, "user"), {"x"}))
        self.assertEqual(search_text(a)[0], "Policy time 10ms.")
        with self.assertRaises(ValueError):
            search_text(a + "\nAdded text")
        self.assertIsNone(prompt("cap10-silent", "published")["instruction"] or None)
