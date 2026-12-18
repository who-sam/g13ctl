#!/usr/bin/env bash
# Uninstaller for g13ctl user binaries, desktop entry, and systemd service.
# Pass --purge to also remove ~/.config/g13ctl and /etc/udev/rules.d/70-g13ctl.rules.
set -euo pipefail

PURGE=0
for arg in "$@"; do
    [[ "$arg" == "--purge" ]] && PURGE=1
done

echo "==> Stopping g13ctld user service..."
systemctl --user disable --now g13ctld.service 2>/dev/null || true
rm -f "${HOME}/.config/systemd/user/g13ctld.service"
systemctl --user daemon-reload 2>/dev/null || true

echo "==> Removing launchers and desktop entry..."
rm -f "${HOME}/.local/bin/g13ctl" "${HOME}/.local/bin/g13ctld" "${HOME}/.local/bin/g13ctl-gui"
rm -f "${HOME}/.local/share/applications/g13ctl.desktop"
rm -f "${HOME}/.local/share/icons/hicolor/scalable/apps/g13ctl.svg"
rm -f "${HOME}/.local/share/icons/hicolor/256x256/apps/g13ctl.png"
if [[ -f "${HOME}/.config/omarchy/icons/papercraft/g13ctl.svg.tpl" ]]; then
    rm -f "${HOME}/.config/omarchy/icons/papercraft/g13ctl.svg.tpl"
    command -v omarchy-theme-set-icons >/dev/null 2>&1 && omarchy-theme-set-icons >/dev/null 2>&1 || true
fi

if [[ $PURGE -eq 1 ]]; then
    echo "==> Purging ~/.config/g13ctl and system udev rules..."
    rm -rf "${HOME}/.config/g13ctl"
    if [[ -f /etc/udev/rules.d/70-g13ctl.rules ]]; then
        sudo rm -f /etc/udev/rules.d/70-g13ctl.rules
        sudo udevadm control --reload || true
    fi
else
    echo "==> Preserved user config at ~/.config/g13ctl/config.toml (pass --purge to remove)."
fi

echo "==> g13ctl uninstalled."
