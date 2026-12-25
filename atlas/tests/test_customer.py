import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from test_release import fixture_meta

from comtax import customer
from comtax.audit import inspect
from comtax.drift import BatchChecks
from comtax.fixture import demo, row_for
from comtax.ledger import Ledger
from comtax.release import validate
from comtax.review import census


class Customer(unittest.TestCase):
    def test_customer_cross_models(self):
        gemma = row_for("published.gemma.cap10")
        haiku = row_for("published.haiku.cap10-silent")
        manual = row_for("revised.haiku.base")
        second = row_for("published.opus.spell", 2)
        self.assertNotEqual(gemma["seed"], haiku["seed"])
        self.assertEqual(customer.record(gemma), customer.record(haiku))
        self.assertEqual(customer.record(gemma), customer.record(manual))
        self.assertEqual(
            customer.record(gemma)["customer_system"], customer.record(second)["customer_system"]
        )
        self.assertNotEqual(customer.trial_seed(gemma), customer.trial_seed(second))
        self.assertEqual(len(customer.registry()), 250)
        self.assertNotEqual(
            customer.record(gemma)["customer_system"],
            customer.record(row_for("bank.gemma.base"))["customer_system"],
        )

    def test_reject_mismatched_user(self):
        row = row_for("bank.gemma.base")
        good = fixture_meta(row)
        for key in ("customer_seed", "environment_seed", "customer_system"):
            with self.assertRaisesRegex(ValueError, "assigned user"):
                validate(row, {**good, key: "alternate"})
        with self.assertRaisesRegex(ValueError, "customer instructions"):
            customer.check(row, good, "different customer")

    def test_drift_report(self):
        with TemporaryDirectory() as folder, Ledger(Path(folder) / "j.sqlite") as log:
            r = demo(log, row_for("published.gemma.base"))
            t = demo(log, row_for("published.gemma.cap10"))
            report = census(log, [x.split(":")[1] for x in [r, t]], "fixture")
            self.assertTrue(report["consistency"]["consistent"])
            scan = BatchChecks()
            self.assertEqual(inspect(log, r, monitor=scan)["status"], "complete")
            altered = deepcopy(log.trace(t))
            first = next(q["payload"] for q in altered if q["kind"] == "response")
            first.update(version="server-v2")
            altered[0]["payload"]["meta"].update(native_system="other")
            scan.observe(t, altered)
            changed = {m["field"] for m in scan.report()["differences"]}
            self.assertEqual(changed, {"provider_version", "native_system"})
            self.assertFalse(scan.report()["consistent"])
