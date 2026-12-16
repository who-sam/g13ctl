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
            exit 0
            ;;
    esac
done

echo "==> g13ctl installer (repository: $REPO_DIR)"

# 1. System-level udev rules, uinput module, and OS packages
if [[ $NO_SUDO -eq 0 ]]; then
    if [[ ! -f /etc/udev/rules.d/70-g13ctl.rules ]] || [[ ! -w /dev/uinput ]] || ! python3 -c "import evdev, gi" >/dev/null 2>&1; then
        echo "==> Running one-time system setup (requires sudo)..."
        sudo "$REPO_DIR/scripts/setup-system.sh"
    else
        echo "==> System udev rules, /dev/uinput, and Python dependencies already configured."
    fi
fi

# 2. Install executable launchers into ~/.local/bin
echo "==> Installing g13ctl, g13ctld, and g13ctl-gui to $BIN_DIR..."
mkdir -p "$BIN_DIR"

cat > "$BIN_DIR/g13ctl" <<EOF
#!/usr/bin/env python3
import sys
sys.path.insert(0, "$SRC_DIR")
from g13ctl.cli import main
raise SystemExit(main())
EOF

cat > "$BIN_DIR/g13ctld" <<EOF
#!/usr/bin/env python3
import sys
sys.path.insert(0, "$SRC_DIR")
from g13ctl.daemon import main
raise SystemExit(main())
EOF

cat > "$BIN_DIR/g13ctl-gui" <<EOF
#!/usr/bin/env python3
import sys
sys.path.insert(0, "$SRC_DIR")
from g13ctl.gui.app import main
raise SystemExit(main())
EOF

chmod 755 "$BIN_DIR/g13ctl" "$BIN_DIR/g13ctld" "$BIN_DIR/g13ctl-gui"

# 3. Install default config if not already present
PYTHONPATH="$SRC_DIR" python3 -c "from g13ctl import config; config.load()"

# 4. Install application icon & desktop entry
echo "==> Installing desktop entry and SVG icon..."
mkdir -p "$ICON_DIR" "$APP_DIR"
install -Dm644 "$REPO_DIR/packaging/g13ctl.svg" "$ICON_DIR/g13ctl.svg"
sed "s|^Exec=.*|Exec=$BIN_DIR/g13ctl-gui|" "$REPO_DIR/packaging/g13ctl.desktop" > "$APP_DIR/g13ctl.desktop"
chmod 644 "$APP_DIR/g13ctl.desktop"
update-desktop-database "$APP_DIR" 2>/dev/null || true

# 5. Install and enable systemd user service
echo "==> Installing systemd user service ($SYSTEMD_USER_DIR/g13ctld.service)..."
mkdir -p "$SYSTEMD_USER_DIR"
install -Dm644 "$REPO_DIR/packaging/g13ctld.service" "$SYSTEMD_USER_DIR/g13ctld.service"

if systemctl --user daemon-reload >/dev/null 2>&1; then
    systemctl --user enable g13ctld.service >/dev/null 2>&1 || true
    systemctl --user restart g13ctld.service >/dev/null 2>&1 || true
    echo "==> g13ctld.service enabled and started."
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
echo "    GUI:    g13ctl-gui"
echo "    Config: ~/.config/g13ctl/config.toml"
