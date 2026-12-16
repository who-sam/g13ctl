"""Tests for MR macro recording event-to-step conversion and state machine."""

from __future__ import annotations

import unittest

from g13ctl import keys as K, recorder


class TestRecorder(unittest.TestCase):
    def test_events_to_steps_merges_tap_and_adds_sleep(self):
        a = K.key_code("a")
        b = K.key_code("b")
        evs = [
            (1.000, a, 1),
            (1.040, a, 0),
            (1.200, b, 1),
            (1.230, b, 0),
        ]
        steps = recorder.events_to_steps(evs)
        self.assertEqual(steps, [["tap", "a"], ["sleep", 160], ["tap", "b"]])

    def test_state_machine(self):
        saved: list[tuple[str, list]] = []
        rec = recorder.Recorder(
            set_led=lambda _on: None,
            set_overlay=lambda _box: None,
            save=lambda k, s: saved.append((k, s)),
        )
        self.assertTrue(rec.on_g13_key("MR", 1))
        self.assertEqual(rec.state, recorder.Recorder.TARGET)
        self.assertTrue(rec.on_g13_key("G5", 1))
        self.assertEqual(rec.state, recorder.Recorder.RECORDING)
        rec.on_output(K.key_code("x"), 1)
        rec.on_output(K.key_code("x"), 0)
        self.assertTrue(rec.on_g13_key("MR", 1))
        self.assertEqual(rec.state, recorder.Recorder.IDLE)
        self.assertEqual(saved, [("G5", [["tap", "x"]])])


if __name__ == "__main__":
    unittest.main()
