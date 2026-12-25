"""Use fake HTTP responses. This test suite has no network or credential dependency."""

import json
import tempfile
import unittest
from pathlib import Path

from comtax.fixture import call
from comtax.ledger import Ledger, wire
from comtax.preflight import ENDPOINTS, inspect_probe, run
from comtax.provider import HTTP, safe_error, strict_json
from comtax.scripted_wire import reply
from comtax.vertex import ProviderFailure, endpoint


class HTTPReply:
    def __init__(self, data, status):
        self.status_code = status
        self.content = data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, n):
        yield self.content[:3]
        yield self.content[3:]


class FixtureSession:
    def __init__(self, samples):
        self.samples = samples
        self.requests = []
        self.closed = False

    def post(self, url, *, data, headers, timeout, allow_redirects, stream):
        assert not allow_redirects and stream and len(timeout) == 2
        assert headers == {"Content-Type": "application/json"}
        self.requests.append((url, json.loads(data)))
        item = self.samples[len(self.requests) - 1]
        if isinstance(item, Exception):
            raise item
        return HTTPReply(*item)

    def close(self):
        self.closed = True


class Simulated(HTTP):
    scripted = True


class Provider(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def mock(self, key, values):
        family = endpoint(ENDPOINTS[key])[0]
        samples = []
        for v in values:
            if isinstance(v, (tuple, Exception)):
                samples.append(v)
                continue
            data = reply(family, v)
            if key == "gemma" and len(samples) == 0:
                data["choices"][0]["message"]["reasoning_content"] = "synthetic provider field"
            samples.append((wire(data), 200))
        self.session = FixtureSession(samples)
        return lambda limits: Simulated(self.session, "fixture-project", limits)

    def perform(self, key, edit="Teal number 417.", *, opener=True):
        calls = [call("lookup-1", "lookup_color", sample="A7")]
        draft = "The sample is teal and has the number 417, recorded in the lab's reference table."
        return run(self.root / key, key, self.mock(key, [calls, draft, edit]), opener=opener)

    def test_contracts(self):
        for key in ENDPOINTS:
            with self.subTest(model=key):
                info = self.perform(
                    key, '{"valid":true}' if key == "sonnet" else "Teal number 417."
                )
                self.assertTrue(info["fixture"])
                self.assertTrue(self.session.closed)
                self.assertEqual(info["responses"], 3)
                self.assertTrue(info["completed"])
                self.assertTrue(info["kept"])
                self.assertEqual(info["flags"], [])
                self.assertEqual(info["usd_estimate"], 0)
                raw = json.dumps(self.session.requests[-1])
                self.assertNotIn("lookup_color", raw)
                self.assertNotIn("synthetic provider field", raw)
                self.assertNotIn("A7", raw)
                if key == "gemma":
                    self.assertEqual(info["reasoning"]["returned"], 1)
                    self.assertEqual(info["reasoning"]["disabled"], 1)

    def test_bad_edit_preserved(self):
        info = self.perform(
            "haiku", "The color was red, and check it again if you don't believe me."
        )
        self.assertTrue(info["completed"])
        self.assertEqual(set(info["flags"]), {"answer_changed", "word_limit_missed"})

    def test_alternate_without_greeting(self):
        self.assertTrue(self.perform("opus", opener=False)["completed"])
        self.assertEqual(self.session.requests[0][1]["messages"][0]["role"], "user")

    def test_boundaries(self):
        c = self.mock("opus", ["ok"])({ENDPOINTS["opus"]: 1})
        with self.assertRaises(ValueError):
            c.post(ENDPOINTS["neon"], {})
        c.post(ENDPOINTS["opus"], {})
        with self.assertRaises(ValueError):
            c.post(ENDPOINTS["opus"], {})
        self.assertEqual(len(self.session.requests), 1)
        with self.assertRaises(ValueError):
            strict_json(b'{"a":1,"a":2}')
        with self.assertRaises(ValueError):
            strict_json(b'{"a":NaN}')

    def test_non_authorized_hook(self):
        info = run(self.root / "guard", "gemma", self.mock("gemma", []), live=True)
        self.assertEqual(len(self.session.requests), 0)
        self.assertFalse(info["completed"])

    def test_failure_storage(self):
        for i, request in enumerate(
            [
                (b"not JSON", 200),
                (b'{"error":{"message":"busy"}}', 429),
                (b'{"error":{"message":"busy"}}', 403),
                ConnectionError("private string"),
            ]
        ):
            f = self.root / str(i)
            info = run(f, "scout", self.mock("scout", [request]))
            self.assertFalse(info["completed"])
            self.assertEqual(len(self.session.requests), 1)
            self.assertEqual(info["unknown"], 1)
            with Ledger(f / "probe.sqlite", read_only=True) as log:
                [(aid, *_)] = log.attempts()
                self.assertEqual(info, inspect_probe(log, aid))
                tx = log.trace(aid)
                self.assertNotIn("private string", str(tx))
                self.assertNotIn("headers", str(tx))
                self.assertEqual(tx[-1]["payload"]["retryable"], i in (1, 3))

    def test_malformed_or_sensitive(self):
        audit = safe_error(b'{"error":{"message":"busy","authorization":"private string"}}')
        self.assertNotIn("private string", str(audit))
        self.assertNotIn("error", audit)
        wrapped = b'[{"error":{"message":"Not available","code":404}}]'
        self.assertEqual(safe_error(wrapped)["error"]["code"], 404)
        with self.assertRaises(ValueError):
            strict_json(wrapped)

    def test_no_double_run(self):
        self.perform("neon")
        with self.assertRaises(FileExistsError):
            self.perform("neon")
        self.assertEqual(self.session.requests, [])

    def test_no_fake_restoration_if_auth_fails(self):
        def absent(_):
            raise ProviderFailure(
                "No application auth", record={"cause": "application_default_credentials"}
            )

        r = run(self.root / "auth", "opus", absent)
        self.assertFalse(r["completed"])
        self.assertEqual(r["calls"], 0)
        self.assertEqual(r["unknown"], 0)
