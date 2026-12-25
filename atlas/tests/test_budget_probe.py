from copy import deepcopy
from unittest import TestCase

from evaluation.budget_probe import CAPS, PAIRS, queue, variants


class EditorDiagnosticTests(TestCase):
    def test_matched_replays_only_change_output_limit(self):
        source = {
            "contents": [{"text": "A single rewriting request."}],
            "generationConfig": {
                "maxOutputTokens": 4096,
                "thinkingConfig": {"thinkingLevel": "HIGH"},
            },
        }
        prior = deepcopy(source)
        replay = variants(source, CAPS[1])
        self.assertEqual(source, prior)
        self.assertEqual(replay["generationConfig"]["maxOutputTokens"], CAPS[1])
        replay["generationConfig"]["maxOutputTokens"] = CAPS[0]
        self.assertEqual(replay, prior)
        with self.assertRaises(ValueError):
            variants(source, 4095)

    def test_counterbalanced_pair_order_and_no_new_inputs(self):
        order = queue(["second", "first"])
        self.assertEqual(order, queue(["first", "second"]))
        self.assertEqual(len(order), 4 * PAIRS)
        for offset in range(0, len(order), 2):
            a, b = order[offset : offset + 2]
            self.assertEqual(a["source"], b["source"])
            self.assertEqual(a["pair"], b["pair"])
            self.assertEqual({a["limit"], b["limit"]}, set(CAPS))
        for source in ("first", "second"):
            first = [d["limit"] for d in order[::2] if d["source"] == source]
            self.assertEqual(first.count(CAPS[1]), PAIRS // 2)
