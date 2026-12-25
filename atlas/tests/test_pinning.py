"""Only realign an image's empty setup commit when both Git trees match."""

import unittest
from unittest.mock import patch

from comtax.repository import pin_clean_base


class Checkout:
    def __init__(self, head="1" * 40, other_tree="a" * 40):
        self.head = head
        self.target_tree = other_tree
        self.checkouts = []

    def git(self, *args):
        if args[0] == "status":
            return ""
        if args == ("rev-parse", "HEAD"):
            return self.head
        if args[:2] == ("rev-parse", "--verify"):
            return "a" * 40 if args[2].startswith(self.head) else self.target_tree
        if args[:3] == ("checkout", "--quiet", "--detach"):
            self.head = args[-1]
            self.checkouts.append(self.head)
            return ""
        raise AssertionError(args)


@patch("comtax.repository.lock", return_value={"issue": {"base": "2" * 40}})
class PinningTest(unittest.TestCase):
    def test_identical_tree_can_drop_empty_setup_commit(self, _):
        box = Checkout()
        self.assertEqual(pin_clean_base(box, "verified", "issue"), "2" * 40)
        self.assertEqual(box.verified_alignment["image_head"], "1" * 40)
        self.assertEqual(box.checkouts, ["2" * 40])
        self.assertEqual(pin_clean_base(box, "dialogue", "issue"), "2" * 40)
        self.assertEqual(len(box.checkouts), 1)

    def test_mismatched_tree_does_not_change_checkout(self, _):
        box = Checkout(other_tree="b" * 40)
        with self.assertRaisesRegex(ValueError, "differs"):
            pin_clean_base(box, "verified", "issue")
        self.assertFalse(box.checkouts)

    def test_pro_keeps_its_own_base(self, lookup):
        box = Checkout()
        self.assertEqual(pin_clean_base(box, "pro", "issue"), "1" * 40)
        lookup.assert_not_called()
        self.assertFalse(box.checkouts)
