"""Tests for Hyprland activewindow event parsing and regex profile matching."""

from __future__ import annotations

import unittest

from g13ctl import hyprland


class TestHyprland(unittest.TestCase):
    def test_parse_event(self):
        self.assertEqual(
            hyprland.parse_event("activewindow>>kitty,whosam@arch:~/Projects"),
            ("kitty", "whosam@arch:~/Projects"),
        )
        self.assertIsNone(hyprland.parse_event("workspace>>2"))
        self.assertIsNone(hyprland.parse_event("malformed"))

    def test_match_profile(self):
        rules = {
            "gaming": ["steam_app_.*", "cs2", "title:Minecraft.*"],
            "work": ["code", "jetbrains-.*"],
        }
        self.assertEqual(hyprland.match_profile(rules, "steam_app_730", "Counter-Strike"), "gaming")
        self.assertEqual(hyprland.match_profile(rules, "java", "Minecraft 1.21"), "gaming")
        self.assertEqual(hyprland.match_profile(rules, "jetbrains-idea", "proj"), "work")
        self.assertIsNone(hyprland.match_profile(rules, "firefox", "GitHub"))


if __name__ == "__main__":
    unittest.main()
