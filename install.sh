#!/usr/bin/env bash
# End-to-end installer for g13ctl on any Linux distribution.
# Usage: ./install.sh [--no-sudo]
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
SRC_DIR="$REPO_DIR/src"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"

NO_SUDO=0
for arg in "$@"; do
    case "$arg" in
        --no-sudo) NO_SUDO=1 ;;
        -h|--help)
            echo "Usage: ./install.sh [--no-sudo]"
            echo "  Installs system dependencies & udev rules (via sudo), CLI/daemon/GUI launchers,"
            echo "  desktop icon & application entry, and enables the g13ctld user systemd service."
            echo "  Set PYTHON=/path/to/python3 to choose the interpreter (default: the system one)."
            exit 0
            ;;
    esac
done

# The distro packages (python-evdev, PySide6, PyGObject) are installed for the
# *system* interpreter. A python3 earlier in PATH (mise, pyenv, conda, a venv)
# would not see them, so the launchers pin the system interpreter explicitly.
if [[ -n "${PYTHON:-}" ]]; then
    PY="$PYTHON"
elif [[ -x /usr/bin/python3 ]]; then
    PY=/usr/bin/python3
else
    PY="$(command -v python3)"
fi
echo "==> g13ctl installer (repository: $REPO_DIR, python: $PY)"

deps_ok() {
    "$PY" - <<'EOF' >/dev/null 2>&1
import evdev, PySide6.QtQuick, PySide6.QtQuickControls2, gi
gi.require_version("PangoCairo", "1.0")
from gi.repository import PangoCairo
EOF
}

# 1. System-level udev rules, uinput module, and OS packages
if [[ $NO_SUDO -eq 0 ]]; then
    if [[ ! -f /etc/udev/rules.d/70-g13ctl.rules ]] || ! cmp -s "$REPO_DIR/packaging/70-g13ctl.rules" /etc/udev/rules.d/70-g13ctl.rules \
        || [[ ! -w /dev/uinput ]] || ! deps_ok; then
        echo "==> Running one-time system setup (requires sudo)..."
        sudo "$REPO_DIR/scripts/setup-system.sh"
    else
        echo "==> System udev rules, /dev/uinput, and Python dependencies already configured."
    fi
fi
if ! deps_ok; then
    echo "warning: $PY cannot import evdev, PySide6 and PangoCairo; the daemon or GUI may not start." >&2
fi

# 2. Install executable launchers into ~/.local/bin
echo "==> Installing g13ctl, g13ctld, and g13ctl-gui to $BIN_DIR..."
mkdir -p "$BIN_DIR"

write_launcher() {
    local name="$1" module="$2"
    cat > "$BIN_DIR/$name" <<EOF
#!$PY
import sys
sys.path.insert(0, "$SRC_DIR")
from $module import main
raise SystemExit(main())
EOF
    chmod 755 "$BIN_DIR/$name"
}
write_launcher g13ctl g13ctl.cli
write_launcher g13ctld g13ctl.daemon
write_launcher g13ctl-gui g13ctl.gui.app

# 3. Install default config if not already present
PYTHONPATH="$SRC_DIR" "$PY" -c "from g13ctl import config; config.load()" \
    || echo "warning: existing ~/.config/g13ctl/config.toml has errors; fix it or open g13ctl-gui." >&2

# 4. Install application icon & desktop entry
echo "==> Installing desktop entry and icon..."
mkdir -p "$APP_DIR"
sed "s|^Exec=.*|Exec=$BIN_DIR/g13ctl-gui|" "$REPO_DIR/packaging/g13ctl.desktop" > "$APP_DIR/g13ctl.desktop"
chmod 644 "$APP_DIR/g13ctl.desktop"
update-desktop-database "$APP_DIR" 2>/dev/null || true

# A neutral grey icon works on any desktop. It sits at a fixed size so that on
# Omarchy the theme-drawn icon below can take the scalable slot.
HICOLOR="${HOME}/.local/share/icons/hicolor"
FALLBACK_PNG="$HICOLOR/256x256/apps/g13ctl.png"
mkdir -p "$(dirname "$FALLBACK_PNG")"
if ! QT_QPA_PLATFORM=offscreen "$PY" - "$SRC_DIR/g13ctl/gui/icons/g13ctl.svg" "$FALLBACK_PNG" <<'EOF2' 2>/dev/null
import sys
from PySide6.QtCore import QRectF
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
app = QGuiApplication([])
img = QImage(256, 256, QImage.Format.Format_ARGB32_Premultiplied)
img.fill(0)
p = QPainter(img)
QSvgRenderer(sys.argv[1]).render(p, QRectF(0, 0, 256, 256))
p.end()
sys.exit(0 if img.save(sys.argv[2]) else 1)
EOF2
then
    install -Dm644 "$SRC_DIR/g13ctl/gui/icons/g13ctl.svg" "$ICON_DIR/g13ctl.svg"
fi

# On Omarchy, app icons are drawn from templates in the current theme's colors
# (the papercraft set). Add ours to the user's layer of that set and let
# Omarchy draw it, so it matches every other app icon and follows theme changes.
if command -v omarchy-theme-set-icons >/dev/null 2>&1; then
    USER_SET="${HOME}/.config/omarchy/icons/papercraft"
    mkdir -p "$USER_SET"
    install -Dm644 "$SRC_DIR/g13ctl/gui/icons/g13ctl.svg.tpl" "$USER_SET/g13ctl.svg.tpl"
    # A plain file here would be kept as "the user's own" and block the themed link.
    if [[ -f "$ICON_DIR/g13ctl.svg" && ! -L "$ICON_DIR/g13ctl.svg" ]]; then
        rm -f "$ICON_DIR/g13ctl.svg"
    fi
    omarchy-theme-set-icons >/dev/null 2>&1 || true
fi
gtk-update-icon-cache -q "$HICOLOR" 2>/dev/null || true

# 5. Install and enable systemd user service
echo "==> Installing systemd user service ($SYSTEMD_USER_DIR/g13ctld.service)..."
mkdir -p "$SYSTEMD_USER_DIR"
install -Dm644 "$REPO_DIR/packaging/g13ctld.service" "$SYSTEMD_USER_DIR/g13ctld.service"

if systemctl --user daemon-reload >/dev/null 2>&1; then
    systemctl --user enable g13ctld.service >/dev/null 2>&1 || true
    if systemctl --user restart g13ctld.service; then
        echo "==> g13ctld.service enabled and started."
    else
        echo "warning: g13ctld.service failed to start; see: journalctl --user -u g13ctld -e" >&2
    fi
else
    echo "==> Note: systemd user bus not reachable in this shell; run:"
    echo "      systemctl --user daemon-reload && systemctl --user enable --now g13ctld.service"
fi

echo ""
echo "==> Running g13ctl doctor:"
"$BIN_DIR/g13ctl" doctor || true

echo ""
echo "==> Installation complete!"
echo "    CLI:    g13ctl status"
echo "    GUI:    g13ctl-gui   (or 'G13 Studio' in the app launcher)"
echo "    Config: ~/.config/g13ctl/config.toml"
