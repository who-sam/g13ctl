"""Daemon key/profile/hardware state handling, without hardware or evdev."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from g13ctl import actions, config, daemon, keys as K, recorder
from g13ctl.lcd.canvas import Canvas, HEIGHT, WIDTH
from g13ctl.output import FakeOutput

CTRL = K.key_code("ctrl")
A = K.key_code("a")
G1 = K.G13_NAME_TO_CODE["G1"]
G2 = K.G13_NAME_TO_CODE["G2"]
MR = K.G13_NAME_TO_CODE["MR"]
STICK_PRESS = K.G13_NAME_TO_CODE["STICK_PRESS"]


def write_cfg(path: Path) -> config.Config:
    cfg = config.Config(
        default_profile="one",
        m_slots=["one", "two"],
        profiles={
            "one": config.Profile(
                name="one",
                stick=config.StickConfig(mode="mouse"),
                keys={
                    "G1": {"type": "key", "keys": "ctrl"},
                    "G2": {"type": "macro", "steps": [["tap", "a"], ["sleep", 5]], "repeat": "while_held"},
                    "STICK_PRESS": {"type": "key", "keys": "a"},
                },
            ),
            "two": config.Profile(
                name="two",
                stick=config.StickConfig(mode="lcd"),
                keys={"G1": {"type": "key", "keys": "b"}},
            ),
        },
    )
    config.save(cfg, path)
    return cfg


class DaemonCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.toml"
        write_cfg(self.path)
        self.d = daemon.Daemon(config_path=self.path, dry_run=True)
        self.out: FakeOutput = self.d.out  # type: ignore[assignment]

    def tearDown(self):
        self.tmp.cleanup()

    def run_async(self, coro):
        return asyncio.run(coro)


class TestKeysAcrossProfileSwitch(DaemonCase):
    def test_held_key_released_after_profile_switch(self):
        async def go():
            await self.d.on_key_event(G1, 1)
            self.assertIn(CTRL, self.out.held)
            self.d.switch_profile("two")
            # still physically held: not released early ...
            self.assertIn(CTRL, self.out.held)
            await self.d.on_key_event(G1, 0)
            # ... and released by the action that pressed it, not profile two's "b"
            self.assertEqual(dict(self.out.held), {})
            self.assertIn((CTRL, 0), self.out.keys())
        self.run_async(go())

    def test_stick_press_released_after_switch_to_lcd_mode(self):
        async def go():
            await self.d.on_key_event(STICK_PRESS, 1)
            self.assertIn(A, self.out.held)
            self.d.switch_profile("two")  # stick mode "lcd": STICK_PRESS is the LCD click
            await self.d.on_key_event(STICK_PRESS, 0)
            self.assertEqual(dict(self.out.held), {})
        self.run_async(go())

    def test_unheld_while_held_macro_stopped_on_switch(self):
        async def go():
            await self.d.on_key_event(G2, 1)
            macro = self.d.pressed_actions["G2"]
            assert isinstance(macro, actions.MacroAction)
            await asyncio.sleep(0.02)
            self.assertTrue(macro.running())
            await self.d.on_key_event(G2, 0)
            await asyncio.sleep(0.02)
            self.assertFalse(macro.running())
            self.assertEqual(dict(self.out.held), {})
        self.run_async(go())

    def test_duplicate_events_ignored(self):
        async def go():
            await self.d.on_key_event(G1, 1)
            await self.d.on_key_event(G1, 1)
            await self.d.on_key_event(G1, 0)
            self.assertEqual(dict(self.out.held), {})
            await self.d.on_key_event(G1, 0)  # release with no press: no-op
            self.assertEqual(self.out.keys(), [(CTRL, 1), (CTRL, 0)])
        self.run_async(go())


class TestRecorderInteraction(DaemonCase):
    def test_key_held_before_mr_is_released(self):
        async def go():
            await self.d.on_key_event(G1, 1)
            await self.d.on_key_event(MR, 1)
            self.assertEqual(self.d.recorder.state, recorder.Recorder.TARGET)
            await self.d.on_key_event(G1, 0)
            self.assertEqual(dict(self.out.held), {})
            await self.d.on_key_event(MR, 0)
            await self.d.on_key_event(MR, 1)  # cancel
            self.assertEqual(self.d.recorder.state, recorder.Recorder.IDLE)
        self.run_async(go())

    def test_recorded_macro_keeps_disk_edits(self):
        async def go():
            # someone (GUI) edits the file after the daemon loaded it
            disk = config.load(self.path)
            disk.profiles["two"].keys["G5"] = {"type": "key", "keys": "f5"}
            config.save(disk, self.path)
            self.d._rec_save("G3", [["tap", "a"]])
            again = config.load(self.path)
            self.assertIn("G5", again.profiles["two"].keys)
            self.assertEqual(again.profiles["one"].keys["G3"]["type"], "macro")
        self.run_async(go())


class TestDisconnect(DaemonCase):
    def test_disconnect_releases_and_centres(self):
        async def go():
            self.d.paths = object()  # type: ignore[assignment]  # pretend connected
            await self.d.on_key_event(G1, 1)
            await self.d.on_key_event(G2, 1)
            self.d.stick.x, self.d.stick.y = 1.0, 0.0
            macro = self.d.pressed_actions["G2"]
            self.d._disconnect_hardware()
            await asyncio.sleep(0.02)
            self.assertEqual(dict(self.out.held), {})
            self.assertFalse(macro.running())  # type: ignore[attr-defined]
            self.assertEqual((self.d.stick.x, self.d.stick.y), (0.0, 0.0))
            self.assertEqual(self.d.pressed_actions, {})
            # the G13 coming back: a fresh press works again
            await self.d.on_key_event(G1, 1)
            self.assertIn(CTRL, self.out.held)
        self.run_async(go())


class TestConfigHandling(unittest.TestCase):
    def test_broken_config_at_start_uses_defaults_and_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            p.write_text("this is [ not toml", encoding="utf-8")
            with self.assertLogs("g13ctld", "ERROR"):
                d = daemon.Daemon(config_path=p, dry_run=True)
            self.assertIsNotNone(d.config_error)
            self.assertIn("default", d.cfg.profiles)
            res = asyncio.run(d._handle_ipc({"cmd": "status"}))
            self.assertTrue(res["config_error"])
            with self.assertRaises(config.ConfigError):
                d._persist(lambda c: None)
            self.assertEqual(p.read_text(encoding="utf-8"), "this is [ not toml")

    def test_custom_frame_follows_invert(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            write_cfg(p)
            d = daemon.Daemon(config_path=p, dry_run=True)
            d.cfg.lcd_invert = True
            blank = Canvas()
            d.custom_canvas = (blank, float("inf"))
            d._flush_lcd(force=True)
            self.assertEqual(sum(d.last_canvas.px), WIDTH * HEIGHT)
            self.assertEqual(sum(blank.px), 0)  # the pushed frame itself is untouched

    def test_flag_parsing(self):
        self.assertFalse(daemon._flag("off"))
        self.assertFalse(daemon._flag("false"))
        self.assertTrue(daemon._flag("on"))
        self.assertFalse(daemon._flag(0))


if __name__ == "__main__":
    unittest.main()


class TestDaemonState(unittest.TestCase):
    def test_pomodoro_survives_a_daemon_restart(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.toml"
            write_cfg(path)
            d1 = daemon.Daemon(config_path=path, dry_run=True)
            # never the user's own state file
            self.assertEqual(d1.state_path.parent, Path(td))
            d1.screens.pomodoro_action("set:30")
            d1.screens.pomodoro_action("start")
            d1._save_pomodoro()

            d2 = daemon.Daemon(config_path=path, dry_run=True)
            p = d2.screens.pomodoro
            self.assertTrue(p.running)
            self.assertEqual(p.current_target_mins(), 30)
            self.assertGreater(p.remaining_s, 29 * 60)

    def test_unreadable_state_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.toml"
            write_cfg(path)
            daemon._state_path(path).write_text("{not json")
            d = daemon.Daemon(config_path=path, dry_run=True)
            self.assertFalse(d.screens.pomodoro.running)
