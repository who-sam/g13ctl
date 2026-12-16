"""Application entry point & minimal styling for g13ctl-gui."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

from .window import MainWindow  # noqa: E402

STUDIO_CSS = """
.studio-card {
    background-color: rgba(255, 255, 255, 0.035);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 14px;
}

.inspector-card {
    background-color: rgba(255, 255, 255, 0.025);
    border-left: 1px solid rgba(255, 255, 255, 0.08);
    padding: 14px;
}

.inspector-header {
    background-color: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 10px;
    padding: 8px 12px;
}

.key-hero-badge {
    background-color: rgba(90, 255, 110, 0.14);
    border: 1px solid rgba(90, 255, 110, 0.45);
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 800;
    font-size: 15px;
    color: #98ffaa;
}

.key-badge {
    background-color: rgba(255, 255, 255, 0.10);
    border-radius: 6px;
    padding: 2px 7px;
    font-weight: 700;
    font-size: 11px;
}

.preset-chip {
    border-radius: 7px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 600;
}

.status-online {
    background-color: rgba(70, 210, 105, 0.14);
    border: 1px solid rgba(70, 210, 105, 0.40);
    border-radius: 999px;
    padding: 3px 11px;
    color: #7ef79a;
    font-weight: 700;
    font-size: 12px;
}

.status-offline {
    background-color: rgba(255, 110, 90, 0.14);
    border: 1px solid rgba(255, 110, 90, 0.40);
    border-radius: 999px;
    padding: 3px 11px;
    color: #ff9c8f;
    font-weight: 700;
    font-size: 12px;
}

.swatch-btn {
    border-radius: 999px;
    min-width: 26px;
    min-height: 26px;
    padding: 3px 10px;
    font-weight: 600;
    font-size: 12px;
}
"""


class G13App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.whosam.g13ctl", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self._css_loaded = False

    def do_activate(self) -> None:
        if not self._css_loaded:
            self._css_loaded = True
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            provider = Gtk.CssProvider()
            provider.load_from_string(STUDIO_CSS)
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )
        win = self.props.active_window
        if not win:
            win = MainWindow(self)
        win.present()


def main(argv: list[str] | None = None) -> int:
    app = G13App()
    return app.run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
