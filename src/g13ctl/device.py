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
    #: every evdev node of the G13 (keys + stick + anything else the kernel splits off)
    events: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return bool(self.keys_event and self.hidraw)


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _has_abs_axes(input_dir: str) -> bool:
    """True if the input device reports absolute axes (sysfs capability bitmap)."""
    bits = _read(os.path.join(input_dir, "capabilities", "abs"))
    return any(ch not in "0 " for ch in bits)


def _input_index(path: str) -> int:
    tail = os.path.basename(path).lstrip("inputevent")
    return int(tail) if tail.isdigit() else 0


def find_g13() -> G13Paths | None:
    for d in sorted(glob.glob(HID_GLOB)):
        p = G13Paths(hid_sysfs=d)
        for hr in glob.glob(os.path.join(d, "hidraw", "hidraw*")):
            p.hidraw = "/dev/" + os.path.basename(hr)
        sticks: list[str] = []
        others: list[str] = []
        # numeric order (input10 after input9), not lexical
        for inp in sorted(glob.glob(os.path.join(d, "input", "input*")), key=_input_index):
            name = _read(os.path.join(inp, "name")).lower()
            ev = glob.glob(os.path.join(inp, "event*"))
            if not ev:
                continue
            node = "/dev/input/" + os.path.basename(ev[0])
            p.events.append(node)
            # the stick is whichever node has absolute axes; the name is only a hint
            if "thumbstick" in name or "joystick" in name or _has_abs_axes(inp):
                sticks.append(node)
            else:
                others.append(node)
        if others:
            p.keys_event = others[-1]
            p.stick_event = sticks[0] if sticks else None
        elif sticks:
            # a single combined node carries keys and axes; the daemon reads both
            # event types from every node, so it serves as the keys node
            p.keys_event = sticks[0]
            p.stick_event = sticks[1] if len(sticks) > 1 else None
        for led in glob.glob(os.path.join(d, "leds", "*")):
            # g13:red:macro_preset_1 -> macro_preset_1 ; g13:rgb:kbd_backlight -> kbd_backlight
            p.leds[os.path.basename(led).split(":")[-1]] = led
        if p.complete:
            return p
    return None


def present() -> bool:
    return bool(glob.glob(HID_GLOB))
