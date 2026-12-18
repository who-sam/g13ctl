"""GUI backend and QML window (needs PySide6; skipped without it)."""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QT_QPA_PLATFORM"] = "offscreen"

try:
    from PySide6.QtCore import QtMsgType, QUrl, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication

    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False

from g13ctl import config


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class BackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        from g13ctl.gui.backend import Backend

        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.toml"
        self.b = Backend(config_path=self.path, connect=False)

    def tearDown(self):
        self.b.shutdown()
        self.tmp.cleanup()

    def reread(self):
        return config.load(self.path)

    def test_creates_default_config(self):
        self.assertTrue(self.path.exists())
        self.assertEqual(self.b.editProfile, "default")

    def test_set_binding_saves_and_validates(self):
        self.assertEqual(self.b.setBinding("G7", {"type": "key", "keys": " Ctrl+Shift+T "}), "")
        self.assertEqual(self.reread().profiles["default"].keys["G7"], {"type": "key", "keys": "ctrl+shift+t"})
        err = self.b.setBinding("G7", {"type": "key", "keys": "ctrl+nosuchkey"})
        self.assertIn("unknown key", err)
        # the bad edit must not replace the good binding
        self.assertEqual(self.reread().profiles["default"].keys["G7"]["keys"], "ctrl+shift+t")
        self.assertEqual(self.b.setBinding("MR", {"type": "key", "keys": "a"}), "MR cannot be bound")

    def test_macro_steps_coerced(self):
        spec = {"type": "macro", "steps": [["tap", "Ctrl+S"], ["sleep", "50"], ["text", "Hi there"]], "repeat": "once"}
        self.assertEqual(self.b.setBinding("G3", spec), "")
        saved = self.reread().profiles["default"].keys["G3"]
        self.assertEqual(saved["steps"], [["tap", "ctrl+s"], ["sleep", 50], ["text", "Hi there"]])

    def test_unbind(self):
        self.b.setBinding("G1", {"type": "none"})
        self.assertNotIn("G1", self.reread().profiles["default"].keys)

    def test_rename_updates_references(self):
        self.b.selectProfile("gaming")
        self.b.setBinding("G5", {"type": "profile", "name": "gaming"})
        self.assertEqual(self.b.renameProfile("fps"), "")
        cfg = self.reread()
        self.assertIn("fps", cfg.profiles)
        self.assertNotIn("gaming", cfg.profiles)
        self.assertEqual(cfg.slot_profiles()[1], "fps")
        self.assertEqual(cfg.profiles["fps"].keys["G5"]["name"], "fps")
        self.assertEqual(list(cfg.profiles), ["default", "fps", "work"])  # order kept

    def test_rename_rejects_duplicates(self):
        self.assertIn("already exists", self.b.renameProfile("work"))
        self.assertIn("reserved", self.b.renameProfile("next"))

    def test_create_and_delete(self):
        self.assertEqual(self.b.createProfile("blender"), "")
        self.assertEqual(self.b.editProfile, "blender")
        self.assertIn("blender", self.reread().profiles)
        self.assertEqual(self.b.deleteProfile(), "")
        self.assertNotIn("blender", self.reread().profiles)

    def test_delete_default_reassigns(self):
        self.b.selectProfile("default")
        self.b.deleteProfile()
        cfg = self.reread()
        self.assertIn(cfg.default_profile, cfg.profiles)

    def test_cannot_delete_last(self):
        self.b.selectProfile("gaming")
        self.b.deleteProfile()
        self.b.selectProfile("work")
        self.b.deleteProfile()
        self.assertNotEqual(self.b.deleteProfile(), "")

    def test_profile_values(self):
        self.b.setProfileValue("color", "#102030")
        self.b.setProfileValue("stickMode", "mouse")
        self.b.setProfileValue("slot", -1)
        self.b._commit_now()  # flush the debounced colour save
        cfg = self.reread()
        p = cfg.profiles["default"]
        self.assertEqual(p.color, (16, 32, 48))
        self.assertEqual(p.stick.mode, "mouse")
        self.assertIsNone(cfg.slot_of("default"))

    def test_bad_match_regex_not_saved(self):
        self.b.setProfileValue("match", "ok, (broken")
        self.b._commit_now()
        self.assertEqual(self.reread().profiles["default"].match, [])

    def test_rotation_keeps_one(self):
        for s in config.SCREENS[1:]:
            self.b.setScreenInRotation(s, False)
        self.b.setScreenInRotation(config.SCREENS[0], False)
        self.assertEqual(self.reread().screens, [config.SCREENS[0]])
        self.b.setScreenInRotation("clock", True)
        self.assertEqual(self.reread().screens, [config.SCREENS[0], "clock"])

    def test_external_edit_is_picked_up(self):
        cfg = self.reread()
        cfg.profiles["work"].brightness = 33
        config.save(cfg, self.path)
        self.b._reload_from_disk()
        self.b.selectProfile("work")
        self.assertEqual(self.b.profile["brightness"], 33)

    def test_broken_config_reported_not_crashing(self):
        self.path.write_text("[general\n")
        self.b._reload_from_disk()
        self.assertIn("TOML", self.b.loadError)

    def test_offline_preview_renders(self):
        self.b._on_offline()
        self.b._render_local()
        self.assertEqual(len(bytes(self.b.frame.data())), 20 * 43)
        self.assertTrue(any(bytes(self.b.frame.data())))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class HelpersTest(unittest.TestCase):
    def test_combo_from_scancode(self):
        from g13ctl.gui.backend import QT_CTRL, QT_SHIFT, combo_from_key

        # evdev KEY_T = 20 -> XKB keycode 28
        self.assertEqual(combo_from_key(28, 0x54, QT_CTRL | QT_SHIFT), "ctrl+shift+t")
        # modifier alone: shift pressed (evdev 42) with its own flag set
        self.assertEqual(combo_from_key(50, 0x01000020, QT_SHIFT), "shift")
        # no scancode (other platforms): fall back to the Qt key
        self.assertEqual(combo_from_key(0, 0x01000031, 0), "f2")
        self.assertEqual(combo_from_key(0, 0x12345678, 0), "")

    def test_short_labels(self):
        from g13ctl.gui.backend import short_label

        self.assertEqual(short_label({"type": "key", "keys": "ctrl+c"}), "Ctrl+\u200bC")
        self.assertEqual(short_label({"type": "lcd", "screen": "stats"}), "System")
        self.assertEqual(short_label({"type": "cmd", "cmd": "/usr/bin/firefox --new"}), "$ firefox")
        self.assertEqual(short_label(None), "")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class WindowTest(unittest.TestCase):
    """Load the real Main.qml and fail on any QML warning."""

    def test_loads_without_warnings(self):
        from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
        from PySide6.QtQuickControls2 import QQuickStyle

        from g13ctl.gui.app import ICON, QML_DIR
        from g13ctl.gui.backend import Backend
        from g13ctl.gui.lcdview import LcdView
        from g13ctl.gui.theme import Theme

        app = QGuiApplication.instance() or QGuiApplication([])
        QQuickStyle.setStyle("Material")
        qmlRegisterType(LcdView, "G13", 1, 0, "LcdView")
        msgs = []

        def handler(mode, _ctx, msg):
            if mode != QtMsgType.QtDebugMsg and "portal" not in msg:
                msgs.append(msg)

        prev = qInstallMessageHandler(handler)
        with tempfile.TemporaryDirectory() as d:
            theme = Theme(theme_dir=Path(d) / "none")
            backend = Backend(config_path=Path(d) / "c.toml", connect=False)
            backend._on_offline()
            engine = QQmlApplicationEngine()
            ctx = engine.rootContext()
            ctx.setContextProperty("theme", theme)
            ctx.setContextProperty("backend", backend)
            ctx.setContextProperty("startPage", 0)
            ctx.setContextProperty("appIcon", QUrl.fromLocalFile(str(ICON)))
            engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
            self.assertTrue(engine.rootObjects())
            win = engine.rootObjects()[0]
            # visit every page and switch profiles to exercise the bindings
            for page in range(4):
                win.setProperty("page", page)
                app.processEvents()
            backend.selectProfile("gaming")
            win.setProperty("selectedKey", "G22")
            app.processEvents()
            backend.shutdown()
            del engine
        qInstallMessageHandler(prev)
        self.assertEqual(msgs, [])


if __name__ == "__main__":
    unittest.main()
