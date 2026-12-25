import unittest

from ops.heartbeat import compact


class ReportingTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(
                worker=i,
                plan="test",
                time="2026-12-25T10:12:00+00:00",
                assigned=4,
                states=dict(complete=2, hold=1, running=1),
                primary=dict(assigned=1, complete=1),
                slots=2,
                problems=[["inactive", "private"]],
                receipts=dict(closed=3, replicated=1, usd=1.23),
                recent={},
                disk_gib=820,
                memory_gib=142,
            )
            for i in (2, 3, 4, 5)
        ]

    def test_numbers_only(self):
        x = compact(self.rows, "test")
        for row in x["workers"]:
            self.assertTrue(all(type(n) is int for n in row.values()))
            self.assertEqual(row["cents"], 123)
            self.assertEqual(row["issues"], 1)
            self.assertFalse("private" in str(row))

    def test_missing_duplicate_or_stale(self):
        with self.assertRaises(ValueError):
            compact(self.rows[:3], "test")
        with self.assertRaises(ValueError):
            compact(self.rows[::-1], "test")
        with self.assertRaises(ValueError):
            compact(self.rows, "other")
        self.rows[2]["time"] = "2026-12-24T09:00:00+00:00"
        with self.assertRaises(ValueError):
            compact(self.rows, "test")

    def test_totals(self):
        self.rows[0]["states"]["complete"] = 5
        with self.assertRaises(ValueError):
            compact(self.rows, "test")
