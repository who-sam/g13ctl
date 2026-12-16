"""Tests for TOML config loading, saving, defaults, and validation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from g13ctl import config


class TestConfig(unittest.TestCase):
    def test_default_round_trip(self):
        cfg = config.default_config()
        text = config.dumps(cfg)
        loaded = config.loads(text)
        self.assertEqual(loaded.default_profile, "default")
        self.assertEqual(loaded.lcd_screen, "stats")
        self.assertEqual(loaded.profiles["default"].stick.mode, "lcd")
        self.assertEqual(loaded.profiles["gaming"].stick.mode, "wasd")
        self.assertEqual(loaded.warnings, [])

    def test_save_and_load_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            cfg = config.load(p)
            self.assertTrue(p.exists())
            cfg.profiles["default"].color = (12, 34, 56)
            config.save(cfg, p)
            reloaded = config.load(p)
            self.assertEqual(reloaded.profiles["default"].color, (12, 34, 56))

    def test_invalid_binding_collected_as_warning(self):
        raw = """
[general]
default_profile = "default"
lcd_screen = "stats"

[profiles.default]
color = [10, 20, 30]

[profiles.default.keys]
G1 = { type = "key", keys = "ctrl+notakey" }
G2 = { type = "key", keys = "ctrl+c" }
NOT_A_KEY = { type = "key", keys = "a" }
"""
        cfg = config.loads(raw)
        self.assertIn("G2", cfg.profiles["default"].keys)
        self.assertNotIn("G1", cfg.profiles["default"].keys)
        self.assertEqual(len(cfg.warnings), 2)

    def test_legacy_profile_lcd_invert_and_slots(self):
        raw = """
[general]
default_profile = "a"
m_slots = ["a", "b"]

[profiles.a]
lcd_invert = true
[profiles.b]
[profiles.c]
"""
        cfg = config.loads(raw)
        self.assertTrue(cfg.lcd_invert)  # migrated from the default profile
        self.assertEqual(cfg.slot_profiles(), ["a", "b", None])
        self.assertEqual(cfg.slot_of("b"), 1)
        self.assertIsNone(cfg.slot_of("c"))
        cfg.set_slot("c", 0)
        self.assertEqual(cfg.slot_profiles(), ["c", "b", None])
        cfg.set_slot("b", None)
        self.assertEqual(cfg.slot_profiles(), ["c", None, None])
        again = config.loads(config.dumps(cfg))
        self.assertEqual(again.slot_profiles(), ["c", None, None])
        self.assertTrue(again.lcd_invert)
        self.assertNotIn("lcd_invert = true\n\n[profiles", config.dumps(cfg).split("[profiles.a]")[1][:40])

    def test_screen_rotation(self):
        cfg = config.loads('[general]\nscreens = ["clock", "bogus", "media"]\n[profiles.default]\n')
        self.assertEqual(cfg.rotation(), ["clock", "media"])
        self.assertEqual(len(cfg.warnings), 1)

    def test_structural_error_raises(self):
        with self.assertRaises(config.ConfigError):
            config.loads("[general]\nlcd_screen = 'invalid_screen'\n[profiles.default]\n")


if __name__ == "__main__":
    unittest.main()
