"""CLI behaviour without a running daemon, argument validation and image loading."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from g13ctl import cli, config, device, ipc
from g13ctl.lcd.device import REPORT_ID, REPORT_LEN

ASSETS = Path(__file__).parent / "assets"


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


class OfflineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.cfg_path = d / "config.toml"
        self.hidraw = d / "hidraw0"
        self.hidraw.write_bytes(b"")
        for p in (
            mock.patch.object(config, "CONFIG_PATH", self.cfg_path),
            mock.patch.object(ipc, "socket_path", return_value=d / "no-daemon.sock"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def fake_g13(self):
        return mock.patch.object(
            device, "find_g13", return_value=device.G13Paths(hid_sysfs="/sys/fake", hidraw=str(self.hidraw))
        )


class TestOffline(OfflineCase):
    def test_notify_draws_directly_without_daemon(self):
        with self.fake_g13():
            rc, _out, err = run("notify", "Build Complete", "All tests passed", "-a", "CI")
        self.assertEqual(rc, 0, err)
        data = self.hidraw.read_bytes()
        self.assertEqual(len(data), REPORT_LEN)
        self.assertEqual(data[0], REPORT_ID)
        self.assertTrue(any(data[32:]))

    def test_lcd_text_and_test_without_daemon(self):
        for argv in (("lcd", "text", "Hello", "world"), ("lcd", "test")):
            self.hidraw.write_bytes(b"")
            with self.fake_g13():
                rc, _out, err = run(*argv)
            self.assertEqual(rc, 0, err)
            self.assertEqual(len(self.hidraw.read_bytes()), REPORT_LEN)

    def test_no_daemon_no_device_is_a_clear_error(self):
        with mock.patch.object(device, "find_g13", return_value=None):
            rc, _out, err = run("notify", "hi")
        self.assertEqual(rc, 1)
        self.assertIn("not running", err)
        self.assertNotIn("Traceback", err)

    def test_save_works_without_daemon(self):
        rc, out, err = run("clock", "24h", "--save")
        self.assertEqual(rc, 0, err)
        self.assertFalse(config.load(self.cfg_path).clock_12h)
        rc, _out, err = run("lcd", "invert", "on", "--save")
        self.assertEqual(rc, 0, err)
        self.assertTrue(config.load(self.cfg_path).lcd_invert)
        rc, _out, err = run("screensaver", "rain", "--save")
        self.assertEqual(rc, 0, err)
        self.assertEqual(config.load(self.cfg_path).screensaver_effect, "rain")
        rc, _out, err = run("prayers", "-c", "London", "--save")
        self.assertEqual(rc, 0, err)
        self.assertEqual(config.load(self.cfg_path).prayer_city, "London")

    def test_without_save_needs_daemon(self):
        rc, _out, err = run("clock", "24h")
        self.assertEqual(rc, 1)
        self.assertIn("not running", err)
        self.assertFalse(self.cfg_path.exists())

    def test_socket_errors_are_reported_not_raised(self):
        with mock.patch.object(ipc, "request", side_effect=PermissionError(13, "Permission denied")):
            rc, _out, err = run("status")
        self.assertEqual(rc, 1)
        self.assertIn("Permission denied", err)


class TestArgs(OfflineCase):
    def test_bad_colors(self):
        for argv in (("color", "zzzzzz"), ("color", "300", "0", "0"), ("color", "1", "2"), ("color", "a", "b", "c")):
            rc, _out, err = run(*argv)
            self.assertEqual(rc, 1, argv)
            self.assertIn("error:", err)

    def test_bad_brightness(self):
        rc, _out, err = run("brightness", "150")
        self.assertEqual(rc, 1)
        self.assertIn("0..100", err)

    def test_pomodoro_status_does_not_switch_screen(self):
        res = {"ok": True, "label": "FOCUS 1/4", "remaining_s": 1500, "running": False}
        with mock.patch.object(ipc, "request", return_value=res) as req:
            rc, out, _err = run("pomodoro", "status")
        self.assertEqual(rc, 0)
        self.assertEqual(req.call_args.kwargs["activate"], False)
        self.assertIn("25:00", out)
        with mock.patch.object(ipc, "request", return_value=res) as req:
            run("pomodoro", "-1")
        self.assertEqual(req.call_args.kwargs, {"action": "-1", "activate": True})


class TestImages(unittest.TestCase):
    def test_bad_pbm_is_a_clear_error(self):
        with tempfile.NamedTemporaryFile(suffix=".pbm", delete=False) as f:
            f.write(b"P4\n160 43\n\xff")  # truncated raster
        self.addCleanup(os.unlink, f.name)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            cli._load_image(Path(f.name))
        self.assertIn("truncated", err.getvalue())

    def test_pbm_matches_pillow_polarity(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        native = cli._load_image(ASSETS / "checker.pbm")
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "checker.png"
            Image.open(ASSETS / "checker.pbm").save(png)
            via_pil = cli._load_image(png)
        self.assertEqual(native.px, via_pil.px)


if __name__ == "__main__":
    unittest.main()
