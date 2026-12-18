"""Config validation holes and save/load round-trip edge cases."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from g13ctl import config


BAD_STRUCTURES = [
    "general = 5\n[profiles.a]\n",
    "notifications = 5\n[profiles.a]\n",
    "[general]\nscreens = 5\n[profiles.a]\n",
    "[general]\nscreens = 'stats'\n[profiles.a]\n",
    "[general]\nm_slots = [[1]]\n[profiles.a]\n",
    "[general]\ndefault_profile = [1]\n[profiles.a]\n",
    "[notifications]\ntimeout = 'soon'\n[profiles.a]\n",
    "[notifications]\nignore_apps = 'x'\n[profiles.a]\n",
    "[profiles.a]\nbrightness = 'max'\n",
    "[profiles.a]\nstick = { deadzone = 'x' }\n",
    "[profiles.a]\nstick = { speed = nan }\n",
    "[profiles.a]\nstick = { accel = 0 }\n",
    "[profiles.a]\nstick = { keys = [1, 2, 3, 4] }\n",
    "[profiles.a]\nkeys = 5\n",
    "[profiles.a]\nmatch = 'kitty'\n",
    "[profiles.a]\nmatch = [3]\n",
]


class TestConfigValidation(unittest.TestCase):
    def test_wrong_types_raise_config_error(self):
        for raw in BAD_STRUCTURES:
            with self.subTest(raw=raw):
                with self.assertRaises(config.ConfigError):
                    config.loads(raw)

    def test_from_dict_non_dict(self):
        with self.assertRaises(config.ConfigError):
            config.from_dict([1, 2])  # type: ignore[arg-type]

    def test_non_string_key_combo_is_dropped_not_crashing(self):
        cfg = config.loads('[profiles.a.keys]\nG1 = { type = "key", keys = 1 }\nG2 = { type = "key", keys = "a" }\n')
        self.assertNotIn("G1", cfg.profiles["a"].keys)
        self.assertIn("G2", cfg.profiles["a"].keys)

    def test_nan_sleep_step_rejected(self):
        self.assertTrue(config.validate_step(["sleep", float("nan")]))
        self.assertTrue(config.validate_step(["sleep", True]))
        self.assertEqual(config.validate_step(["sleep", 10]), [])

    def test_missing_stick_table_defaults_to_lcd(self):
        cfg = config.loads("[profiles.a]\n")
        self.assertEqual(cfg.profiles["a"].stick.mode, "lcd")


class TestConfigSave(unittest.TestCase):
    def test_unicode_and_control_chars_round_trip(self):
        cfg = config.default_config()
        name = "game \U0001F3AE \x7f"
        cfg.profiles[name] = config.Profile(name=name, keys={"G1": {"type": "text", "text": "hi"}})
        cfg.profiles["default"].keys["G2"] = {"type": "cmd", "cmd": "echo '\x7f' é \U0001F600"}
        again = config.loads(config.dumps(cfg))
        self.assertIn(name, again.profiles)
        self.assertEqual(again.profiles["default"].keys["G2"]["cmd"], "echo '\x7f' é \U0001F600")

    def test_save_unserialisable_raises_config_error(self):
        cfg = config.default_config()
        cfg.profiles["default"].keys["G1"] = {"type": "key", "keys": "a", "junk": None}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(config.ConfigError):
                config.save(cfg, Path(tmp) / "config.toml")

    def test_save_is_utf8_atomic_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            cfg = config.default_config()
            cfg.profiles["default"].keys["G1"] = {"type": "cmd", "cmd": "echo مرحبا"}
            config.save(cfg, p)
            config.save(cfg, p)
            self.assertEqual(os.listdir(tmp), ["config.toml"])
            self.assertIn("مرحبا", p.read_bytes().decode("utf-8"))
            self.assertEqual(config.load(p).profiles["default"].keys["G1"]["cmd"], "echo مرحبا")

    def test_invalid_utf8_file_is_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            p.write_bytes(b"[profiles.a]\nmatch = ['\xff']\n")
            with self.assertRaises(config.ConfigError):
                config.load(p)


if __name__ == "__main__":
    unittest.main()


PROFILE = '[profiles.default]\n'


class TestScreenOrder(unittest.TestCase):
    def test_profile_screen_is_last_by_default(self):
        self.assertEqual(config.SCREENS[-1], "profile")

    def test_old_default_order_moves_to_the_new_one(self):
        old = '[general]\nscreens = ["stats", "clock", "media", "profile", "pomodoro", "prayers", "screensaver"]\n' + PROFILE
        self.assertEqual(config.loads(old).rotation(), config.SCREENS)

    def test_a_chosen_order_is_kept(self):
        mine = '[general]\nscreens = ["clock", "profile", "media"]\n' + PROFILE
        self.assertEqual(config.loads(mine).rotation(), ["clock", "profile", "media"])
