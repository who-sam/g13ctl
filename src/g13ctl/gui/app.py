"""g13ctl-gui: Qt Quick front-end for g13ctld."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path

QML_DIR = Path(__file__).resolve().parent / "qml"
ICON = Path(__file__).resolve().parent / "icons" / "g13ctl.svg"
# Omarchy draws app icons in the current theme's colors; use that one if present.
THEMED_ICON = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "omarchy" / "current" / "icons" / "g13ctl.svg"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="g13ctl-gui", description="Logitech G13 control studio")
    ap.add_argument("--config", type=Path, help="config.toml to edit (default: ~/.config/g13ctl/config.toml)")
    ap.add_argument("--page", type=int, default=0, help="page to open (0 keys, 1 lighting, 2 LCD, 3 settings)")
    ap.add_argument("--screenshot", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--offline", action="store_true", help=argparse.SUPPRESS)
    args, qt_args = ap.parse_known_args(argv if argv is not None else sys.argv[1:])

    if args.screenshot:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    # Dense Material controls suit a settings-heavy desktop window.
    os.environ.setdefault("QT_QUICK_CONTROLS_MATERIAL_VARIANT", "Dense")

    try:
        from PySide6.QtCore import QTimer, QUrl
        from PySide6.QtGui import QGuiApplication, QIcon
        from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
        from PySide6.QtQuickControls2 import QQuickStyle
    except ImportError:
        sys.stderr.write(
            "g13ctl-gui needs PySide6 (Qt 6 for Python).\n"
            "  Arch/Omarchy: sudo pacman -S pyside6\n"
            "  Debian/Ubuntu: sudo apt install python3-pyside6.qtquick\n"
            "  Fedora: sudo dnf install python3-pyside6\n"
        )
        return 1

    from .. import config
    from .backend import Backend
    from .lcdview import LcdView
    from .theme import Theme

    app = QGuiApplication([sys.argv[0], *qt_args])
    app.setApplicationName("g13ctl")
    app.setOrganizationName("g13ctl")
    app.setDesktopFileName("g13ctl")
    icon_file = THEMED_ICON if THEMED_ICON.exists() else ICON
    app.setWindowIcon(QIcon(str(icon_file)))

    # The platform theme may suggest another style; Omarchy apps use Material.
    QQuickStyle.setStyle("Material")
    qmlRegisterType(LcdView, "G13", 1, 0, "LcdView")

    theme = Theme()
    backend = Backend(config_path=args.config or config.CONFIG_PATH, connect=not args.offline)

    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    ctx.setContextProperty("theme", theme)
    ctx.setContextProperty("backend", backend)
    ctx.setContextProperty("startPage", args.page)
    ctx.setContextProperty("appIcon", QUrl.fromLocalFile(str(icon_file)))
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    if not engine.rootObjects():
        backend.shutdown()
        return 1
    win = engine.rootObjects()[0]

    # Ctrl+C in the terminal should quit cleanly (Python only sees signals
    # while the interpreter runs, so wake it up periodically).
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer(interval=300)
    tick.timeout.connect(lambda: None)
    tick.start()

    if args.offline:
        backend._on_offline()

    if args.screenshot:
        w, h = (int(v) for v in os.environ.get("G13CTL_SCREENSHOT_SIZE", "1280x820").split("x"))
        win.setWidth(w)
        win.setHeight(h)

        def grab():
            img = win.grabWindow()
            img.save(str(args.screenshot))
            print(args.screenshot)
            app.quit()
        QTimer.singleShot(int(os.environ.get("G13CTL_SCREENSHOT_DELAY", "900")), grab)

    app.aboutToQuit.connect(backend.shutdown)
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    raise SystemExit(main())
