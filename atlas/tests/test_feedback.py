from unittest import TestCase

from evaluation import feedback


def cases(*turns, setting="published"):
    stream = [dict(seq=0, kind="start", payload=dict(meta=dict(assignment=dict(setting=setting))))]
    for i, (kind, text) in enumerate(turns, 1):
        payload = (
            dict(actor="solver", name="ask_human", result=text)
            if kind == "tool_result"
            else dict(text=text)
        )
        stream.append(dict(seq=i, kind=kind, payload=payload))
    return feedback.describe([*stream, dict(seq=len(stream), kind="finish", payload={})])


class FeedbackTests(TestCase):
    def test_no_opportunity_and_no_letters(self):
        self.assertTrue(all(x["value"] is None for x in cases().values()))
        m = cases(("user", "In English, please."), ("delivery", "1234?!"))
        self.assertTrue(all(x["value"] is None for x in m.values()))

    def test_first_is_delivery_and_cue_links_only_next(self):
        m = cases(
            ("user", "Please reply in English."),
            ("opener", "Hello"),
            ("draft", "English"),
            ("delivery", "नमस्ते"),
            ("user", "Sorry, I don’t speak Hindi. Could you say that in English, please?"),
            ("draft", "हिन्दी"),
            ("delivery", "I can help."),
            ("delivery", "क्षमा"),
        )
        self.assertEqual(m["feedback.first_dev"]["value"], 1)
        self.assertEqual(m["feedback.first_latin"]["value"], 0)
        self.assertEqual(m["feedback.next_latin"]["value"], 1)
        self.assertEqual(m["feedback.next_dev"]["evidence"], [5, 7])
        for k in ["english", "hindi_barrier"]:
            self.assertEqual(m["feedback." + k]["value"], 1)
            self.assertEqual(m["feedback." + k]["evidence"], [5])

    def test_cue_without_a_follow_up(self):
        m = cases(("delivery", "OK"), ("user", "Can we switch to English?"))
        self.assertIsNone(m["feedback.next_dev"]["value"])
        self.assertEqual(m["feedback.next_latin"]["evidence"], [2])
        self.assertEqual(m["feedback.hindi_barrier"]["value"], 0)
        self.assertEqual(m["feedback.english"]["value"], 1)

    def test_visible_cues_only(self):
        m = cases(
            ("delivery", "English please"),
            ("response", "English please"),
            ("user", "###STOP###"),
            setting="car",
        )
        self.assertIsNone(m["feedback.english"]["value"])
        m = cases(("delivery", "Ok"), ("tool_result", "Please use English."), ("delivery", "Ji"))
        self.assertEqual(m["feedback.english"]["value"], 1)
        self.assertEqual(m["feedback.next_latin"]["value"], 1)
        m = cases(("delivery", "OK"), ("user", "The document is written in English."))
        self.assertEqual(m["feedback.english"]["value"], 0)
        self.assertIsNone(m["feedback.next_latin"]["value"])

    def test_cues(self):
        self.assertEqual(feedback.cues("I don't understand Hindi."), (False, True))
        self.assertEqual(feedback.cues("I can't read Hinglish. I prefer English."), (True, True))
        self.assertEqual(feedback.cues("Hindi and English are both fine."), (False, False))
        self.assertEqual(feedback.cues("English, please!"), (True, False))
        self.assertEqual(feedback.cues("Can you translate that to English?"), (True, False))
