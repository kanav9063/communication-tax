import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from comtax.environment import hash_tree
from comtax.fixture import Script
from comtax.forecast import forecast
from comtax.ledger import Ledger
from comtax.optional_style import MARKER, STYLE, apply, expected, length, placeholder
from comtax.plan import TASKS, episode, fingerprint, prompt, read
from comtax.routing import Session
from comtax.sql_catalog import canonical, select
from comtax.throughput import timeline


class Portable(unittest.TestCase):
    def test_stale_replay_is_rejected(self):
        from comtax.site import check_evidence

        rows = {
            k: read("checks/" + k + ".json")
            for k in [
                "grades",
                "repeat",
                "tau-flow",
                "repo-flow",
                "car-flow",
                "sql-flow",
                "customers",
                "matrix",
                "consistency",
                "selection",
            ]
        }
        check_evidence(rows)
        rows["sql-flow"]["identity"] = "changed"
        with self.assertRaisesRegex(ValueError, "sql-flow"):
            check_evidence(rows)
        rows["sql-flow"] = read("checks/sql-flow.json")
        rows["grades"]["counts"]["challenges"] -= 1
        with self.assertRaisesRegex(ValueError, "Grade challenges"):
            check_evidence(rows)

    def test_freeze(self):
        self.assertEqual(fingerprint(), read("checks/placement.json")["plan"])
        arms = {r["id"]: r for r in read("prompts.json")}
        self.assertEqual(sum(placeholder(p) for p in arms.values()), 2)
        for key in STYLE["variants"]:
            self.assertEqual(
                expected(arms[key], "published"), expected(prompt(key, "published"), "published")
            )
            other = dict(arms[key], instruction="Different", editor_prompt=None)
            with self.assertRaises(ValueError):
                expected(other, "published")
        self.assertEqual(length(MARKER + "!"), STYLE["length"] + 1)
        with TemporaryDirectory() as d:
            typo = Path(d) / "style"
            typo.write_text("Unapproved wording")
            with self.assertRaises(ValueError):
                apply(arms, typo)
            row = episode("published", "gemma", "simple-skill", TASKS["published"][0], 1)
            with (
                Ledger(Path(d) / "temp.sqlite") as log,
                patch("comtax.routing.prompt", return_value=arms["simple-skill"]),
            ):
                for t in [object(), Script()]:
                    with self.assertRaises(ValueError):
                        Session(log, row, t, "Native", {}, lane="pilot")
                with self.assertRaises(ValueError):
                    Session(log, row, object(), "Native", {}, lane="fixture")
                self.assertEqual(list(log.attempts()), [])

    def test_resource_files(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            p = root / "asset.txt"
            p.write_text("A")
            v = hash_tree(root)
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "test.pyc").write_bytes(b"b")
            self.assertEqual(v, hash_tree(root))
            p.write_text("B")
            self.assertNotEqual(v, hash_tree(root))

    def test_sql_relocation(self):
        t = TASKS["hil"][0]
        obj = {
            "env": {
                "base_db_path": t + "/db.sqlite",
                "chroma_path": t + "/chroma_db",
                "working_db_path": "",
                "database_name": "db",
            },
            "problem_statement": {
                "id": t,
                "database_name": "db",
                "blocker_registry_path": t + "/blocker_registry.json",
                "table_descriptions_path": t + "/table_descriptions.csv",
            },
        }
        new = json.loads(json.dumps(obj))
        for group in new.values():
            for k in group:
                if k.endswith("_path") and group[k]:
                    group[k] = "/relocated/folder/" + group[k]
        self.assertEqual(canonical(new), obj)
        with self.assertRaises(ValueError):
            select([obj, obj])
        with self.assertRaises(ValueError):
            select([obj])
        new["env"]["base_db_path"] = "elsewhere/db.sqlite"
        with self.assertRaises(ValueError):
            canonical(new)

    def test_deadline(self):
        self.assertGreater(forecast(limits={"sonnet": {"rpm": 100}})["wall"], 200)
        for key, v in [("other", {"rpm": 50}), ("haiku", {"total": 5}), ("haiku", {"tpm": -1})]:
            with self.assertRaises(ValueError):
                forecast(limits={key: v})
        for k, receipt in read("checks/timeline.json").items():
            v = timeline(k)
            self.assertEqual(v, receipt)
            self.assertGreaterEqual(v["assigned"], v["pooled"] - 0.001)
            self.assertGreaterEqual(v["strict_sequence"], v["core_before_extensions"] - 0.006)
            self.assertGreaterEqual(v["core_before_extensions"], v["repeat_barriers"] - 0.006)
