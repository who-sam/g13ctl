"""Tests for stick -> LCD navigation edge detection."""

from __future__ import annotations

import unittest

from g13ctl.lcd.nav import REPEAT_DELAY, REPEAT_EVERY, StickNav


class TestStickNav(unittest.TestCase):
    def test_flick_once(self):
        n = StickNav()
        self.assertIsNone(n.update(0.2, 0.0, 0.0))
        self.assertEqual(n.update(0.0, -0.9, 0.0), "up")
        self.assertIsNone(n.update(0.0, -0.9, 0.1))
        self.assertIsNone(n.update(0.0, -0.9, 5.0))  # up/down never repeat
        self.assertIsNone(n.update(0.0, 0.0, 5.1))
        self.assertEqual(n.update(0.0, 0.9, 5.2), "down")

    def test_left_right_repeat(self):
        n = StickNav()
        self.assertEqual(n.update(0.9, 0.0, 0.0), "right")
        self.assertIsNone(n.update(0.9, 0.0, REPEAT_DELAY - 0.01))
        self.assertEqual(n.update(0.9, 0.0, REPEAT_DELAY), "right")
        self.assertIsNone(n.update(0.9, 0.0, REPEAT_DELAY + REPEAT_EVERY / 2))
        self.assertEqual(n.update(0.9, 0.0, REPEAT_DELAY + REPEAT_EVERY), "right")

    def test_must_recentre_before_new_direction(self):
        n = StickNav()
        self.assertEqual(n.update(0.9, 0.0, 0.0), "right")
        self.assertIsNone(n.update(0.0, 0.9, 0.05))  # rolled to down without centring
        self.assertIsNone(n.update(0.0, 0.1, 0.1))
        self.assertEqual(n.update(0.0, 0.9, 0.15), "down")


if __name__ == "__main__":
    unittest.main()
