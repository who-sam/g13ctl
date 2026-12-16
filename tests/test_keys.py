"""Tests for G13 key tables, combo parsing, and US character mapping."""

from __future__ import annotations

import unittest

from g13ctl import keys as K


class TestKeys(unittest.TestCase):
    def test_g13_tables(self):
        self.assertEqual(len(K.G_KEYS), 22)
        for name in K.BINDABLE + K.RESERVED:
            code = K.G13_NAME_TO_CODE[name]
            self.assertEqual(K.G13_CODE_TO_NAME[code], name)

    def test_combo_parse_and_format(self):
        codes = K.parse_combo("ctrl+shift+t")
        self.assertEqual(codes, [29, 42, 20])
        self.assertEqual(K.combo_name(codes), "ctrl+shift+t")

    def test_mouse_aliases(self):
        self.assertEqual(K.parse_combo("lmb"), [0x110])
        self.assertIn(0x110, K.MOUSE_BUTTONS)

    def test_invalid_combo(self):
        for bad in ("", "ctrl+", "unknownkey"):
            with self.assertRaises(K.KeyNameError):
                K.parse_combo(bad)

    def test_char_to_key(self):
        self.assertEqual(K.char_to_key("a"), (30, False))
        self.assertEqual(K.char_to_key("A"), (30, True))
        self.assertEqual(K.char_to_key("!"), (2, True))
        self.assertIsNone(K.char_to_key("€"))


if __name__ == "__main__":
    unittest.main()
