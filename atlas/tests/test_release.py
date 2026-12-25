"""Adversarial changes to the release checklist. These tests do not authorize trials."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from comtax import placement
from comtax.fixture import row_for
from comtax.identity import bindings, expected, pin
from comtax.ledger import digest
from comtax.plan import TASKS, episode, read
from comtax.release import LIMITS, RELEASE, REQUIRED, adapter, code_receipt, validate
from comtax.routing import plan_hash


def fixture_meta(row):
    meta = dict(
        git_sha="f" * 40,
        approval_id="synthetic-test",
        task_hash=expected(row),
        worker=placement.worker_for(row),
        benchmark_rev="fixture-1",
        evaluator="test-only",
        image_digest="sha256:" + digest("test"),
        run_config=digest(read("transport.json")),
        step_limit=LIMITS[row["setting"]],
        limits={"steps": LIMITS[row["setting"]]},
        adapter=adapter(row["setting"]),
        loaded=expected(row),
    )
    if row["setting"] in ("published", "revised", "bank"):
        from comtax.customer import record

        meta.update(record(row))
    receipt = {n: digest("test fixture " + n) for n in REQUIRED}
    receipt.update(
        wave=row["wave"],
        model=row["model"],
        setting=row["setting"],
        plan=plan_hash(),
        runtime=code_receipt(),
        schema=RELEASE,
        worker=meta["worker"],
        placement=read("checks/placement.json")["map_hash"],
        approval=digest(meta["approval_id"]),
        environment_id=digest(
            {
                n: meta[n]
                for n in ("benchmark_rev", "image_digest", "run_config", "limits", "evaluator")
            }
        ),
        git_sha=meta["git_sha"],
    )
    return dict(meta, release_receipt=receipt)


class Release(unittest.TestCase):
    def test_problem_table(self):
        d = bindings()
        self.assertEqual(digest(d), read("checks/bindings.json")["digest"])
        self.assertEqual(sum(map(len, d.values())), 750)
        for s in TASKS:
            self.assertEqual(set(d[s]), set(TASKS[s]))
            self.assertEqual(len(set(d[s].values())), len(d[s]))
        for s, t in [
            ("published", "revised"),
            ("verified", "opening"),
            ("dialogue", "opening"),
            ("sql", "hil"),
        ]:
            self.assertEqual(set(d[s]), set(d[t]))
            self.assertTrue(all(d[s][k] != d[t][k] for k in d[s]))
        with self.assertRaisesRegex(ValueError, "loaded problem"):
            pin(row_for("published.gemma.base"), {"different": True})

    def test_release_mutation(self):
        for key in [
            "published.haiku.cap10",
            "car.gemma.base",
            "hil.gemma.plain",
            "verified.gemma.base",
        ]:
            row = row_for(key)
            meta = fixture_meta(row)
            self.assertEqual(validate(row, meta), digest(meta["release_receipt"]))
            for name in [
                "loaded",
                "task_hash",
                "adapter",
                "approval_id",
                "image_digest",
                "git_sha",
                "run_config",
                "step_limit",
                "benchmark_rev",
                "evaluator",
            ]:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    validate(row, dict(meta, **{name: "replaced"}))
            for name in [
                *REQUIRED,
                "placement",
                "plan",
                "runtime",
                "model",
                "worker",
                "wave",
                "environment_id",
                "setting",
            ]:
                other = deepcopy(meta)
                other["release_receipt"][name] = ""
                with self.subTest(receipt=name), self.assertRaises(ValueError):
                    validate(row, other)
            # Changing both fields cannot move a task to a different worker.
            other = deepcopy(meta)
            other["worker"] = other["release_receipt"]["worker"] = 2 + (meta["worker"] - 1) % 4
            with self.assertRaisesRegex(ValueError, "Wrong worker"):
                validate(row, other)

    def test_repeats_and_parents(self):
        for s in TASKS:
            for t in TASKS[s]:

                def pick(a, r):
                    return placement.worker_for(episode(s, "gemma", a, t, r))

                self.assertNotEqual(pick("base", 1), pick("base", 2))
                self.assertEqual(pick("cap10-silent", 2), pick("base", 2))

    def test_misplaced_table(self):
        fake = read("blocks.json")
        fake["published.gemma"][0] = "22"
        placement.table.cache_clear()
        self.addCleanup(placement.table.cache_clear)
        with patch.object(placement, "read", return_value=fake), self.assertRaises(ValueError):
            placement.table()
