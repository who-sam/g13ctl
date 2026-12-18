"""Tests for LCD canvas, BDF text rendering, and hidraw report packing."""

from __future__ import annotations

import unittest

from g13ctl.lcd.canvas import HEIGHT, WIDTH, Canvas, font, wrap
from g13ctl.lcd.device import HEADER_LEN, REPORT_ID, REPORT_LEN, pack
from g13ctl.lcd.screens import ScreenManager, fmt_clock
from g13ctl.notifications import Notification


class TestLcdPack(unittest.TestCase):
    def test_report_size_and_header(self):
        c = Canvas()
        buf = pack(c)
        self.assertEqual(len(buf), REPORT_LEN)
        self.assertEqual(buf[0], REPORT_ID)
        self.assertEqual(buf[1:HEADER_LEN], bytes(HEADER_LEN - 1))
        self.assertEqual(buf[HEADER_LEN:], bytes(960))

    def test_pixel_bit_positions(self):
        c = Canvas()
        # Top-left pixel (0, 0) -> byte 32, bit 0 (0x01)
        c.set(0, 0, 1)
        # Pixel (0, 7) -> byte 32, bit 7 (0x80)
        c.set(0, 7, 1)
        # Pixel (0, 8) -> second row of 8-pixel vertical strips: byte 32 + 160, bit 0
        c.set(0, 8, 1)
        # Bottom-right visible pixel (159, 42) -> strip 5 (42 // 8 == 5), bit 2 (42 % 8 == 2)
        c.set(159, 42, 1)

        buf = pack(c)
        self.assertEqual(buf[32], 0x81)
        self.assertEqual(buf[32 + 160], 0x01)
        self.assertEqual(buf[32 + 5 * 160 + 159], 1 << 2)

    def test_bits_round_trip(self):
        c = Canvas()
        c.text(2, 2, "G13 Test", "8x16")
        c.bar(0, 25, 100, 8, 0.5)
        raw = c.to_bits()
        c2 = Canvas.from_bits(raw)
        self.assertEqual(c.px, c2.px)

    def test_wrap_and_screens(self):
        lines = wrap("hello world from the logitech g13 lcd screen", 80, "5x8")
        self.assertGreaterEqual(len(lines), 2)
        for ln in lines:
            self.assertLessEqual(font("5x8").text_width(ln), 80)

        sm = ScreenManager("stats")
        for scr in ("stats", "clock", "media", "profile"):
            sm.set_screen(scr)
            frame = sm.render(now=100.0)
            self.assertEqual(len(pack(frame)), REPORT_LEN)
            self.assertGreater(sum(frame.px), 0)

        sm.push_notification(Notification("app", "Summary", "Body text", urgency=2))
        nframe = sm.render(now=200.0)
        self.assertGreater(sum(nframe.px), 0)
        # Critical notification stays even after timeout until dismissed
        nframe_late = sm.render(now=500.0)
        self.assertEqual(nframe.px, nframe_late.px)
        sm.dismiss()
        self.assertEqual(len(sm.notifications), 0)

    def test_arabic_notification_shaping_and_rtl(self):
        sm = ScreenManager("stats")
        sm.push_notification(Notification("تيليجرام", "رسالة جديدة", "مرحباً بك في لوحة التحكم G13"))
        frame = sm.render(now=10.0)
        # Body area (y >= 10) must have lit pixels and right-aligned RTL text
        body_Lit = sum(frame.px[10 * WIDTH :])
        self.assertGreater(body_Lit, 50)
        right_half = sum(frame.get(x, y) for y in range(10, HEIGHT) for x in range(WIDTH // 2, WIDTH))
        self.assertGreater(right_half, 30)

    def test_clock_12h_and_24h_formatting(self):
        import time

        midnight = time.struct_time((2026, 10, 22, 0, 5, 9, 3, 295, 0))
        afternoon = time.struct_time((2026, 10, 22, 15, 42, 7, 3, 295, 0))
        self.assertEqual(fmt_clock(midnight, clock_12h=True, seconds=True), "12:05:09 AM")
        self.assertEqual(fmt_clock(midnight, clock_12h=True, seconds=False), "12:05 AM")
        self.assertEqual(fmt_clock(afternoon, clock_12h=True, seconds=True), "03:42:07 PM")
        self.assertEqual(fmt_clock(afternoon, clock_12h=False, seconds=True), "15:42:07")

    def test_omarchy_screensaver_effects(self):
        sm = ScreenManager("screensaver")
        for eff in ("auto", "samurai", "musashi_field", "musashi_rain", "musashi_zen", "rain", "scan", "wave", "swarm", "bounce"):
            sm.screensaver_effect = eff
            f1 = sm.render(now=1.5)
            f2 = sm.render(now=2.2)
            self.assertEqual(len(pack(f1)), REPORT_LEN)
            self.assertGreater(sum(f1.px), 50)
            self.assertNotEqual(f1.px, f2.px, f"Effect {eff} should animate between frames")

    def test_pomodoro_screen_and_controls(self):
        sm = ScreenManager("pomodoro")
        f_paused = sm.render(now=100.0)
        self.assertEqual(len(pack(f_paused)), REPORT_LEN)
        self.assertGreater(sum(f_paused.px), 100)
        self.assertFalse(sm.pomodoro.running)
        self.assertEqual(sm.pomodoro.selected_idx, 0)

        # click on START
        sm.navigate("click", now=100.0)
        self.assertTrue(sm.pomodoro.running)
        f_running = sm.render(now=110.0)
        self.assertNotEqual(f_paused.px, f_running.px)
        self.assertEqual(sm.pomodoro.remaining(110.0), 25 * 60 - 10)

        # ►► selects the duration button, click cycles 25m -> 30m and keeps
        # the 11 s already done
        sm.navigate("right", now=111.0)
        sm.navigate("right", now=111.0)
        self.assertEqual(sm.pomodoro.selected_idx, 2)
        sm.navigate("click", now=111.0)
        self.assertEqual(sm.pomodoro.current_target_mins(), 30)
        self.assertEqual(sm.pomodoro.remaining(111.0), 30 * 60 - 11)
        self.assertTrue(sm.pomodoro.running)

        # selection is clamped (no wrap-around)
        for _ in range(6):
            sm.navigate("right", now=112.0)
        self.assertEqual(sm.pomodoro.selected_idx, 3)

        # skipping doesn't count as a completed focus session, and a running
        # timer keeps running into the next phase
        sm.pomodoro_action("skip", now=112.0)
        self.assertEqual(sm.pomodoro.phase, "short_break")
        self.assertEqual(sm.pomodoro.completed_focus, 0)
        self.assertTrue(sm.pomodoro.running)
        sm.pomodoro_action("reset", now=120.0)
        self.assertEqual(sm.pomodoro.remaining(120.0), 5 * 60)

    def test_pomodoro_dock_skip_and_guarded_reset(self):
        sm = ScreenManager("pomodoro")
        sm.navigate("click", now=0.0)            # START
        sm.navigate("right", now=1.0)            # SKIP
        sm.navigate("click", now=60.0)
        self.assertEqual(sm.pomodoro.phase, "short_break")
        self.assertTrue(sm.pomodoro.running)
        sm.navigate("right", now=61.0)
        sm.navigate("right", now=61.0)           # RESET
        self.assertEqual(sm.pomodoro.selected_idx, 3)
        sm.navigate("click", now=90.0)           # first click only asks
        self.assertTrue(sm.pomodoro.running)
        self.assertLess(sm.pomodoro.remaining(90.0), 5 * 60)
        sm.render(now=90.5)                      # shows the question
        sm.navigate("click", now=91.0)           # second click resets
        self.assertFalse(sm.pomodoro.running)
        self.assertEqual(sm.pomodoro.remaining(91.0), 5 * 60)
        # a click after the question timed out asks again
        sm.navigate("left", now=92.0)
        sm.navigate("left", now=92.0)
        sm.navigate("left", now=92.0)
        sm.navigate("click", now=92.0)           # START
        sm.navigate("right", now=93.0)
        sm.navigate("right", now=93.0)
        sm.navigate("right", now=93.0)
        sm.navigate("click", now=100.0)
        sm.navigate("click", now=104.0)          # too late: asks again
        self.assertTrue(sm.pomodoro.running)

    def test_pomodoro_state_round_trip(self):
        from g13ctl.lcd.pomodoro import PomodoroState, pomodoro_from_dict, pomodoro_to_dict
        st = PomodoroState()
        st.start(now=0.0)
        st.tick(now=300.0)
        d = pomodoro_to_dict(st, now=300.0, wall=10_000.0)
        # the daemon was down for 2 minutes: the countdown carried on meanwhile
        back = pomodoro_from_dict(d, now=5.0, wall=10_120.0)
        self.assertTrue(back.running)
        self.assertAlmostEqual(back.remaining_s, 25 * 60 - 420, delta=0.2)
        # down for longer than what was left: the focus finished, break is next
        done = pomodoro_from_dict(d, now=5.0, wall=10_000.0 + 3600)
        self.assertEqual(done.phase, "short_break")
        self.assertFalse(done.running)
        self.assertEqual(done.total_completed, 1)
        # junk is ignored rather than crashing the daemon
        junk = pomodoro_from_dict({"phase": 3, "total_s": "x", "running": "yes"}, now=0.0, wall=0.0)
        self.assertEqual(junk.phase, "focus")
        self.assertFalse(junk.running)

    def test_pomodoro_runs_off_screen(self):
        sm = ScreenManager("pomodoro")
        sm.pomodoro_action("set:1", now=0.0)
        sm.pomodoro_action("start", now=0.0)
        sm.set_screen("clock")
        from unittest import mock

        with mock.patch("g13ctl.lcd.pomodoro.subprocess.Popen"):  # no real desktop notification
            sm.tick(now=1.0)
            sm.tick(now=61.0)
        self.assertEqual(sm.pomodoro.phase, "short_break")
        self.assertTrue(sm.notifications)  # completion alert queued even though not on screen

    def test_prayer_times_screen_and_controls(self):
        sm = ScreenManager("prayers", prayer_city="Cairo")
        f1 = sm.render(now=100.0)
        self.assertEqual(len(pack(f1)), REPORT_LEN)
        self.assertGreater(sum(f1.px), 100)
        nxt = sm.prayers.schedule_snapshot()["next_idx"]
        sm.navigate("left" if nxt else "right", now=101.0)
        self.assertIsNotNone(sm.prayers.selected_idx)
        f2 = sm.render(now=101.2)
        self.assertNotEqual(f1.px, f2.px)
        sm.navigate("click", now=102.0)  # back to the upcoming prayer
        self.assertIsNone(sm.prayers.selected_idx)
        self.assertEqual(sm.prayers.city, "Cairo")  # the stick never changes settings

    def test_media_screen_and_controls(self):
        from unittest import mock

        from g13ctl.media import NowPlaying

        sm = ScreenManager("media")
        f_idle = sm.render(now=10.0)
        self.assertEqual(len(pack(f_idle)), REPORT_LEN)
        self.assertGreater(sum(f_idle.px), 80)

        sm.media = NowPlaying(
            player="Spotify",
            bus_name="org.mpris.MediaPlayer2.spotify",
            status="Playing",
            title="Midnight City",
            artist="M83",
            album="Hurry Up, We're Dreaming",
            position_s=84.0,
            length_s=243.0,
            sampled_at=10.0,
        )
        f_play1 = sm.render(now=10.0)
        f_play2 = sm.render(now=11.0)
        self.assertNotEqual(f_idle.px, f_play1.px)
        self.assertNotEqual(f_play1.px, f_play2.px)
        self.assertAlmostEqual(sm.media.current_position(12.5), 86.5, places=2)

        # default selection is play/pause; ► then click = next
        self.assertEqual(sm.media_hud.selected_idx, 1)
        with mock.patch("g13ctl.lcd.screens.media_control", return_value=True) as ctl:
            sm.navigate("right", now=20.0)
            eff = sm.navigate("click", now=20.1)
            self.assertEqual(eff, ("media", "next", True))
            ctl.assert_called_once()
            sm.navigate("right", now=20.2)
            sm.navigate("right", now=20.3)
            self.assertEqual(sm.navigate("click", now=20.4), ("media", "vol_up", True))

    def test_navigation_grammar(self):
        sm = ScreenManager("stats", rotation=["stats", "clock", "media"])
        sm.navigate("down", now=1.0)
        self.assertEqual(sm.screen, "clock")
        sm.navigate("up", now=1.0)
        sm.navigate("up", now=1.0)
        self.assertEqual(sm.screen, "media")  # wraps within the rotation
        sm.set_screen("prayers")              # outside the rotation (e.g. an L-key)
        sm.navigate("down", now=1.0)
        self.assertEqual(sm.screen, "stats")
        # ◄ ► and click on a screen without controls do nothing
        self.assertIsNone(sm.navigate("click", now=1.0))
        self.assertEqual(sm.screen, "stats")
        # a notification on top eats the event and is dismissed
        sm.push_notification(Notification("app", "hi", "there"))
        sm.navigate("down", now=2.0)
        self.assertEqual(sm.screen, "stats")
        self.assertFalse(sm.notifications)
        # "dismiss" never changes the screen
        sm.set_screen("dismiss")
        self.assertEqual(sm.screen, "stats")

    def test_profile_screen_picks_profile(self):
        from g13ctl.lcd.screens import ProfileInfo

        sm = ScreenManager("profile")
        sm.profile = ProfileInfo(name="a", slot=0, slots=["a", None, "c"])
        sm.navigate("right", now=1.0)
        self.assertEqual(sm.profile_sel, 2)  # skips the empty M2
        self.assertEqual(sm.navigate("click", now=1.0), ("profile", "c"))


if __name__ == "__main__":
    unittest.main()
