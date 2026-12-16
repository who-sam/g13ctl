"""Key naming: G13 physical keys <-> evdev codes, and key-combo parsing for output.

Evdev code values come from linux/input-event-codes.h. They are hard-coded here
(stable kernel ABI) so this module, the config layer and the GUI work without
python-evdev installed.
"""

from __future__ import annotations

# --------------------------------------------------------------------------
# G13 input side (what the lg-g15 kernel driver emits)
# --------------------------------------------------------------------------

KEY_MACRO1 = 0x290
KEY_MACRO_RECORD_START = 0x2B0
KEY_MACRO_PRESET1 = 0x2B3
KEY_KBD_LCD_MENU1 = 0x2B8
KEY_LIGHTS_TOGGLE = 0x21E
BTN_THUMB = 0x121
BTN_BASE = 0x126
BTN_BASE2 = 0x127

G13_CODE_TO_NAME: dict[int, str] = {}
for _i in range(22):
    G13_CODE_TO_NAME[KEY_MACRO1 + _i] = f"G{_i + 1}"
for _i in range(3):
    G13_CODE_TO_NAME[KEY_MACRO_PRESET1 + _i] = f"M{_i + 1}"
G13_CODE_TO_NAME[KEY_MACRO_RECORD_START] = "MR"
for _i in range(5):
    G13_CODE_TO_NAME[KEY_KBD_LCD_MENU1 + _i] = f"L{_i + 1}"
G13_CODE_TO_NAME[KEY_LIGHTS_TOGGLE] = "LIGHT"
G13_CODE_TO_NAME[BTN_THUMB] = "STICK_LEFT"
G13_CODE_TO_NAME[BTN_BASE] = "STICK_DOWN"
G13_CODE_TO_NAME[BTN_BASE2] = "STICK_PRESS"

G13_NAME_TO_CODE = {v: k for k, v in G13_CODE_TO_NAME.items()}

G_KEYS = [f"G{i}" for i in range(1, 23)]
M_KEYS = ["M1", "M2", "M3"]
L_KEYS = [f"L{i}" for i in range(1, 6)]
STICK_BUTTONS = ["STICK_LEFT", "STICK_DOWN", "STICK_PRESS"]
#: keys whose binding the user may configure per profile
BINDABLE = G_KEYS + L_KEYS + STICK_BUTTONS
#: keys with fixed behaviour handled by the daemon
RESERVED = M_KEYS + ["MR", "LIGHT"]

# --------------------------------------------------------------------------
# Output side (what we emit through uinput)
# --------------------------------------------------------------------------

_OUT: dict[str, int] = {
    "esc": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9,
    "9": 10, "0": 11, "minus": 12, "equal": 13, "backspace": 14, "tab": 15,
    "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23,
    "o": 24, "p": 25, "leftbrace": 26, "rightbrace": 27, "enter": 28,
    "leftctrl": 29, "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35,
    "j": 36, "k": 37, "l": 38, "semicolon": 39, "apostrophe": 40, "grave": 41,
    "leftshift": 42, "backslash": 43, "z": 44, "x": 45, "c": 46, "v": 47,
    "b": 48, "n": 49, "m": 50, "comma": 51, "dot": 52, "slash": 53,
    "rightshift": 54, "kpasterisk": 55, "leftalt": 56, "space": 57,
    "capslock": 58, "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63,
    "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68, "numlock": 69,
    "scrolllock": 70, "kp7": 71, "kp8": 72, "kp9": 73, "kpminus": 74,
    "kp4": 75, "kp5": 76, "kp6": 77, "kpplus": 78, "kp1": 79, "kp2": 80,
    "kp3": 81, "kp0": 82, "kpdot": 83, "102nd": 86, "f11": 87, "f12": 88,
    "kpenter": 96, "rightctrl": 97, "kpslash": 98, "sysrq": 99,
    "rightalt": 100, "home": 102, "up": 103, "pageup": 104, "left": 105,
    "right": 106, "end": 107, "down": 108, "pagedown": 109, "insert": 110,
    "delete": 111, "mute": 113, "volumedown": 114, "volumeup": 115,
    "power": 116, "kpequal": 117, "pause": 119, "kpcomma": 121,
    "leftmeta": 125, "rightmeta": 126, "compose": 127, "stop": 128,
    "again": 129, "undo": 131, "copy": 133, "open": 134, "paste": 135,
    "find": 136, "cut": 137, "help": 138, "menu": 139, "calc": 140,
    "sleep": 142, "wakeup": 143, "mail": 155, "bookmarks": 156,
    "computer": 157, "back": 158, "forward": 159, "nextsong": 163,
    "playpause": 164, "previoussong": 165, "stopcd": 166, "refresh": 173,
    "f13": 183, "f14": 184, "f15": 185, "f16": 186, "f17": 187, "f18": 188,
    "f19": 189, "f20": 190, "f21": 191, "f22": 192, "f23": 193, "f24": 194,
    "print": 210, "search": 217, "brightnessdown": 224, "brightnessup": 225,
    "media": 226,
    # mouse buttons
    "mouse_left": 0x110, "mouse_right": 0x111, "mouse_middle": 0x112,
    "mouse_side": 0x113, "mouse_extra": 0x114,
}

ALIASES: dict[str, str] = {
    "ctrl": "leftctrl", "control": "leftctrl", "lctrl": "leftctrl", "rctrl": "rightctrl",
    "shift": "leftshift", "lshift": "leftshift", "rshift": "rightshift",
    "alt": "leftalt", "lalt": "leftalt", "ralt": "rightalt", "altgr": "rightalt",
    "super": "leftmeta", "meta": "leftmeta", "win": "leftmeta", "cmd": "leftmeta",
    "lsuper": "leftmeta", "rsuper": "rightmeta",
    "return": "enter", "escape": "esc", "del": "delete", "ins": "insert",
    "pgup": "pageup", "pgdn": "pagedown", "bksp": "backspace",
    "-": "minus", "=": "equal", "[": "leftbrace", "]": "rightbrace",
    ";": "semicolon", "'": "apostrophe", "`": "grave", "\\": "backslash",
    ",": "comma", ".": "dot", "period": "dot", "/": "slash",
    "prtsc": "print", "printscreen": "print",
    "play": "playpause", "next": "nextsong", "prev": "previoussong",
    "lmb": "mouse_left", "rmb": "mouse_right", "mmb": "mouse_middle",
    "mouse_back": "mouse_side", "mouse_forward": "mouse_extra",
    "volup": "volumeup", "voldown": "volumedown",
}

OUT_NAME_TO_CODE = dict(_OUT)
OUT_CODE_TO_NAME = {v: k for k, v in _OUT.items()}
MOUSE_BUTTONS = {v for k, v in _OUT.items() if k.startswith("mouse_")}
KEYBOARD_CODES = sorted(v for v in _OUT.values() if v not in MOUSE_BUTTONS)

MODIFIERS = {"leftctrl", "rightctrl", "leftshift", "rightshift", "leftalt",
             "rightalt", "leftmeta", "rightmeta"}


class KeyNameError(ValueError):
    pass


def key_code(name: str) -> int:
    """Resolve one output key name (case-insensitive, aliases allowed) to a code."""
    n = name.strip().lower()
    if n.startswith("key_"):
        n = n[4:]
    n = ALIASES.get(n, n)
    try:
        return OUT_NAME_TO_CODE[n]
    except KeyError:
        raise KeyNameError(f"unknown key name: {name!r}") from None


def parse_combo(combo: str) -> list[int]:
    """'ctrl+shift+t' -> [29, 42, 20]. A literal '+' key can be written 'plus'."""
    if not combo or not combo.strip():
        raise KeyNameError("empty key combo")
    parts = [p for p in combo.replace(" ", "").split("+")]
    if any(p == "" for p in parts):
        raise KeyNameError(f"malformed combo: {combo!r}")
    codes = []
    for p in parts:
        if p.lower() == "plus":
            codes.extend([OUT_NAME_TO_CODE["leftshift"], OUT_NAME_TO_CODE["equal"]])
        else:
            codes.append(key_code(p))
    return codes


def combo_name(codes: list[int]) -> str:
    """Inverse of parse_combo using friendly short names."""
    short = {"leftctrl": "ctrl", "leftshift": "shift", "leftalt": "alt", "leftmeta": "super"}
    names = []
    for c in codes:
        n = OUT_CODE_TO_NAME.get(c, f"key_{c}")
        names.append(short.get(n, n))
    return "+".join(names)


# US layout character table for TextAction: char -> (code, shift)
_US_SHIFTED = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7",
    "*": "8", "(": "9", ")": "0", "_": "minus", "+": "equal", "{": "leftbrace",
    "}": "rightbrace", ":": "semicolon", '"': "apostrophe", "~": "grave",
    "|": "backslash", "<": "comma", ">": "dot", "?": "slash",
}
_US_PLAIN = {
    " ": "space", "\n": "enter", "\t": "tab", "-": "minus", "=": "equal",
    "[": "leftbrace", "]": "rightbrace", ";": "semicolon", "'": "apostrophe",
    "`": "grave", "\\": "backslash", ",": "comma", ".": "dot", "/": "slash",
}


def char_to_key(ch: str) -> tuple[int, bool] | None:
    """Map a character to (keycode, needs_shift) for a US layout; None if untypeable."""
    if "a" <= ch <= "z" or "0" <= ch <= "9":
        return OUT_NAME_TO_CODE[ch], False
    if "A" <= ch <= "Z":
        return OUT_NAME_TO_CODE[ch.lower()], True
    if ch in _US_PLAIN:
        return OUT_NAME_TO_CODE[_US_PLAIN[ch]], False
    if ch in _US_SHIFTED:
        return OUT_NAME_TO_CODE[_US_SHIFTED[ch]], True
    return None
