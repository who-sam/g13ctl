"""Pomodoro state machine, canvas Pango fallback, and screen rotation edge cases."""

from __future__ import annotations

import unittest
from unittest import mock

from g13ctl.lcd import canvas
from g13ctl.lcd.canvas import WIDTH, Canvas
from g13ctl.lcd.pomodoro import MAX_MINUTES, PHASE_FOCUS, PHASE_LONG_BREAK, PHASE_SHORT_BREAK, PomodoroState
from g13ctl.lcd.screens import ScreenManager


class TestPomodoro(unittest.TestCase):
    def test_minus_never_adds_time(self):
        p = PomodoroState()
        p.start(now=0.0)
        p.tick(now=25 * 60 - 30)  # 30 s left
        self.assertAlmostEqual(p.remaining_s, 30.0)
        p.adjust_minutes(-1, now=25 * 60 - 30)
        self.assertLessEqual(p.remaining_s, 30.0)
        p.adjust_minutes(-5, now=25 * 60 - 30)
        self.assertGreater(p.remaining_s, 0.0)

    def test_minus_clamps_to_one_minute(self):
        p = PomodoroState()
        p.adjust_minutes(-30, now=0.0)
        self.assertEqual(p.remaining_s, 60.0)
        self.assertEqual(p.focus_mins, 1)

    def test_duration_fits_two_digit_readout(self):
        p = PomodoroState()
        p.set_duration_minutes(500, now=0.0)
        self.assertEqual(p.current_target_mins(), MAX_MINUTES)
        for _ in range(30):
            p.adjust_minutes(5, now=0.0)
        self.assertLessEqual(p.remaining_s, MAX_MINUTES * 60)

    def test_pause_resume_has_no_drift(self):
        p = PomodoroState()
        p.start(now=0.0)
        p.tick(now=10.0)
        p.pause(now=10.0)
        p.tick(now=500.0)
        p.start(now=1000.0)
        p.tick(now=1005.0)
        self.assertAlmostEqual(p.remaining_s, 25 * 60 - 15)

    def test_long_break_after_four_sessions(self):
        p = PomodoroState()
        seen = []
        for _ in range(8):
            p.next_phase(now=0.0)
            seen.append(p.phase)
        self.assertEqual(
            seen,
            [PHASE_SHORT_BREAK, PHASE_FOCUS] * 3 + [PHASE_LONG_BREAK, PHASE_FOCUS],
        )
        self.assertEqual(p.session_idx, 1)
        self.assertEqual(p.total_completed, 4)


class TestPangoFallback(unittest.TestCase):
    def test_fallback_stays_inside_its_box(self):
        with mock.patch.object(canvas, "_pango_context", return_value=None):
            c = Canvas()
            h = c.pango_text(40, 0, "a very long title that would overflow the box" * 3, width=50)
        self.assertGreater(h, 0)
        lit_x = [x for y in range(c.h) for x in range(WIDTH) if c.get(x, y)]
        self.assertTrue(lit_x)
        self.assertGreaterEqual(min(lit_x), 40)
        self.assertLess(max(lit_x), 90)

    def test_zero_width_box_draws_nothing(self):
        c = Canvas()
        self.assertEqual(c.pango_text(WIDTH, 0, "x"), 0)
        self.assertEqual(sum(c.px), 0)


class TestRotation(unittest.TestCase):
    def test_prev_from_outside_rotation_goes_to_last(self):
        sm = ScreenManager("stats", rotation=["stats", "clock", "media"])
        sm.set_screen("prayers")
        sm.set_screen("prev")
        self.assertEqual(sm.screen, "media")

    def test_empty_rotation_does_not_crash(self):
        sm = ScreenManager("stats")
        sm.rotation = []
        sm.set_screen("next")
        self.assertNotEqual(sm.screen, "stats")


if __name__ == "__main__":
    unittest.main()
