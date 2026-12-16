"""Locate the G13 in sysfs and resolve its device nodes."""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass, field

VID = 0x046D
PID = 0xC21C
HID_GLOB = f"/sys/bus/hid/devices/0003:{VID:04X}:{PID:04X}.*"


@dataclass
class G13Paths:
    hid_sysfs: str
    keys_event: str | None = None
    stick_event: str | None = None
    hidraw: str | None = None
    leds: dict[str, str] = field(default_factory=dict)  # short name -> sysfs dir

    @property
    def complete(self) -> bool:
        return bool(self.keys_event and self.hidraw)


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def find_g13() -> G13Paths | None:
    for d in sorted(glob.glob(HID_GLOB)):
        p = G13Paths(hid_sysfs=d)
        for hr in glob.glob(os.path.join(d, "hidraw", "hidraw*")):
            p.hidraw = "/dev/" + os.path.basename(hr)
        for inp in sorted(glob.glob(os.path.join(d, "input", "input*"))):
            name = _read(os.path.join(inp, "name")).lower()
            ev = glob.glob(os.path.join(inp, "event*"))
            if not ev:
                continue
            node = "/dev/input/" + os.path.basename(ev[0])
            if "thumbstick" in name or "joystick" in name:
                p.stick_event = node
            else:
                p.keys_event = node
        for led in glob.glob(os.path.join(d, "leds", "*")):
            # g13:red:macro_preset_1 -> macro_preset_1 ; g13:rgb:kbd_backlight -> kbd_backlight
            p.leds[os.path.basename(led).split(":")[-1]] = led
        if p.complete:
            return p
    return None


def present() -> bool:
    return bool(glob.glob(HID_GLOB))
