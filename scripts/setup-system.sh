#!/usr/bin/env bash
# Cross-distribution system setup for g13ctl (requires root / sudo).
# Installs OS dependencies, uinput module config, and udev seat ACL rules.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ $EUID -ne 0 ]]; then
    echo "error: scripts/setup-system.sh must be run with sudo" >&2
    exit 1
fi

echo "==> Detecting Linux package manager and installing system dependencies..."
if command -v pacman >/dev/null 2>&1; then
    pacman -S --needed --noconfirm \
        python python-evdev python-gobject python-cairo python-pillow \
        gtk4 libadwaita pango libnotify
elif command -v apt-get >/dev/null 2>&1; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y \
        python3 python3-evdev python3-gi python3-gi-cairo python3-cairo python3-pil \
        gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-pango-1.0 gir1.2-pangocairo-1.0 \
        libnotify-bin udev
elif command -v dnf >/dev/null 2>&1; then
    dnf install -y \
        python3 python3-evdev python3-gobject python3-cairo python3-pillow \
        gtk4 libadwaita pango libnotify systemd-udev
elif command -v zypper >/dev/null 2>&1; then
    zypper --non-interactive install \
        python3 python3-evdev python3-gobject python3-gobject-Gdk python3-cairo python3-Pillow \
        typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-Pango-1_0 typelib-1_0-PangoCairo-1_0 \
        libnotify-tools udev
else
    echo "warning: unknown package manager; ensure python3-evdev, PyGObject, GTK4, libadwaita, and PangoCairo are installed." >&2
fi

echo "==> Installing udev rules (/etc/udev/rules.d/70-g13ctl.rules)..."
install -Dm644 packaging/70-g13ctl.rules /etc/udev/rules.d/70-g13ctl.rules

echo "==> Enabling kernel uinput module (/etc/modules-load.d/uinput.conf)..."
install -dm755 /etc/modules-load.d
echo uinput > /etc/modules-load.d/uinput.conf
modprobe uinput 2>/dev/null || true

echo "==> Reloading and triggering udev rules..."
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --subsystem-match=input --subsystem-match=misc --subsystem-match=leds
udevadm trigger --action=add --subsystem-match=leds --sysname-match='g13:*' || true
udevadm settle

echo "==> System setup complete!"
