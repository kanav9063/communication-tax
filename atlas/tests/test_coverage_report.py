"""Numeric-only audit projection, including partially blocked comparisons."""

import unittest
from copy import deepcopy

from ops.coverage_report import compact


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {
            "plan": "test",
            "study": {"repeats": 2},
            "blocks": {"bank.gemma": ["23", "45"]},
            "cells": [
                {
                    "cell": "bank.gemma.base",
                    "setting": "bank",
                    "model": "gemma",
                    "arm": "base",
                    "n": 2,
                },
                {"cell": "bank.gemma.retired", "arm": "retired"},
            ],
            "checks": {
                "enrollment": {
                    "change_hash": "change",
                    "cells": 1,
                    "records": 4,
                    "change": {"retired": ["retired"]},
                }
            },
        }
        self.names = [
            "bank.gemma.base.001.1",
            "bank.gemma.base.001.2",
            "bank.gemma.base.002.1",
            "bank.gemma.base.002.2",
        ]
        self.rows = []
        for worker, (run, state) in enumerate(
            zip(self.names, ["closed", "unstarted", "open", "incomplete"], strict=True), 2
        ):
            self.rows.append(
                dict(
                    worker=worker,
                    utc="2026-12-25T16:00:00+00:00",
                    plan="test",
                    change="change",
                    records={run: dict(status=state, body="private")},
                    counts={state: 1},
                )
            )

    def test_counts_and_no_host_fields(self):
        data = compact(self.catalog, self.rows, {"bank": [self.names[1]]})
        self.assertEqual(data["cells"]["bank.gemma.base"], [1, 1, 0, 1, 0, 1] + [0] * 10)
        self.assertNotIn("private", str(data))
        self.assertNotIn(self.names[1], str(data))

    def test_ambiguous_or_impossible_holds(self):
        for holds in (
            {"bank": [self.names[0]]},
            {"bank": [self.names[1]] * 2},
            {"new": []},
            {"bank": ["absent"]},
        ):
            with self.assertRaises(ValueError):
                compact(self.catalog, self.rows, holds)

    def test_inventory_controls(self):
        for change in (
            {"counts": {"open": 2}},
            {"records": {}, "counts": {}},
            {"utc": "2026-12-25T15:00:00+00:00"},
            {"plan": "wrong"},
            {"change": "wrong"},
            {"worker": 4},
        ):
            rows = deepcopy(self.rows)
            rows[0].update(change)
            with self.assertRaises(ValueError):
                compact(self.catalog, rows, {})
