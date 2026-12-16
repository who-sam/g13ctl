"""Tests for D-Bus Notify monitor line parsing and HTML stripping."""

from __future__ import annotations

import json
import unittest

from g13ctl.notifications import clean, parse_monitor_line


class TestNotifications(unittest.TestCase):
    def test_clean_markup(self):
        self.assertEqual(clean("Hello <b>world</b> &amp; friends<br>line 2"), "Hello world & friends\nline 2")

    def test_parse_busctl_json_line(self):
        sample = {
            "type": "method_call",
            "interface": "org.freedesktop.Notifications",
            "member": "Notify",
            "payload": {
                "type": "susssasa{sv}i",
                "data": [
                    "Firefox",
                    0,
                    "",
                    "Download complete",
                    "<b>report.pdf</b> saved",
                    [],
                    {"urgency": {"type": "y", "data": 2}},
                    5000,
                ],
            },
        }
        n = parse_monitor_line(json.dumps(sample))
        self.assertIsNotNone(n)
        assert n is not None
        self.assertEqual(n.app, "Firefox")
        self.assertEqual(n.summary, "Download complete")
        self.assertEqual(n.body, "report.pdf saved")
        self.assertTrue(n.critical)
        self.assertEqual(n.timeout_ms, 5000)

    def test_replaces_id_and_progress_hint(self):
        from g13ctl.lcd.screens import ScreenManager

        sample = {
            "type": "method_call",
            "interface": "org.freedesktop.Notifications",
            "member": "Notify",
            "payload": {
                "type": "susssasa{sv}i",
                "data": [
                    "Audio",
                    42,
                    "audio-volume-high",
                    "Master Volume",
                    "",
                    [],
                    {"value": {"type": "i", "data": 65}},
                    2000,
                ],
            },
        }
        n1 = parse_monitor_line(json.dumps(sample))
        assert n1 is not None
        self.assertEqual(n1.replaces_id, 42)
        self.assertEqual(n1.progress, 65)

        sm = ScreenManager("stats")
        sm.push_notification(n1)
        sample["payload"]["data"][6]["value"]["data"] = 80
        n2 = parse_monitor_line(json.dumps(sample))
        assert n2 is not None
        sm.push_notification(n2)
        self.assertEqual(len(sm.notifications), 1)
        self.assertEqual(sm.notifications[0].progress, 80)


if __name__ == "__main__":
    unittest.main()
