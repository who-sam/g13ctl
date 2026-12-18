"""Configuration: dataclasses, validation, TOML load/save.

Reading uses the stdlib ``tomllib``; writing uses a small purpose-built dumper so
that per-key bindings stay readable as inline tables (one line per key).
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import keys as K

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "g13ctl"
CONFIG_PATH = CONFIG_DIR / "config.toml"

#: every LCD screen, in the default ▲ / ▼ rotation order (the profile screen
#: last: it is a status page you visit rarely, not one to pass on the way)
SCREENS = ["stats", "clock", "media", "pomodoro", "prayers", "screensaver", "profile"]
#: the default order of earlier versions; a config still holding exactly it was
#: never chosen by the user, so it moves to the new default
_OLD_DEFAULT_SCREENS = ["stats", "clock", "media", "profile", "pomodoro", "prayers", "screensaver"]
PRAYER_CITIES = [
    "Cairo",
    "Alexandria",
    "Makkah",
    "Madinah",
    "Riyadh",
    "Jerusalem",
    "Dubai",
    "Doha",
    "Kuwait",
    "Amman",
    "Istanbul",
    "London",
    "New York",
]
SCREENSAVER_EFFECTS = [
    "auto",
    "samurai",
    "musashi_field",
    "musashi_rain",
    "musashi_zen",
    "rain",
    "scan",
    "wave",
    "swarm",
    "bounce",
]
#: What the thumbstick does. Exactly one job at a time, chosen per profile:
#:   lcd     navigate the LCD (▲▼ switch screen, ◄► move selection, click = select)
#:   mouse   move the mouse cursor
#:   wasd    W/A/S/D keys (or custom ``keys``)
#:   arrows  arrow keys (or custom ``keys``)
#:   none    stick disabled
STICK_MODES = ["lcd", "mouse", "wasd", "arrows", "none"]
STICK_MODE_LABELS = {
    "lcd": "LCD navigation",
    "mouse": "Mouse",
    "wasd": "WASD keys",
    "arrows": "Arrow keys",
    "none": "Off",
}
LCD_TARGETS = SCREENS + ["next", "prev", "dismiss"]
BINDING_TYPES = ["none", "key", "text", "cmd", "macro", "profile", "lcd"]
MACRO_OPS = ["down", "up", "tap", "sleep", "text"]
MACRO_REPEAT = ["once", "while_held", "toggle"]


def _rotation(screens: list[str]) -> list[str]:
    return list(SCREENS) if screens == _OLD_DEFAULT_SCREENS else screens


class ConfigError(ValueError):
    pass


# --------------------------------------------------------------------------
# dataclasses
# --------------------------------------------------------------------------

@dataclass
class StickConfig:
    mode: str = "lcd"
    deadzone: int = 20          # percent of half-range
    speed: float = 1.0          # mouse mode multiplier
    accel: float = 1.6          # mouse mode response curve exponent
    keys: list[str] | None = None  # custom up,left,down,right keys for key modes

    def direction_keys(self) -> list[str]:
        if self.keys:
            return list(self.keys)
        return ["up", "left", "down", "right"] if self.mode == "arrows" else ["w", "a", "s", "d"]

    def to_dict(self) -> dict:
        d = {"mode": self.mode, "deadzone": self.deadzone, "speed": self.speed, "accel": self.accel}
        if self.keys:
            d["keys"] = list(self.keys)
        return d


@dataclass
class Profile:
    name: str
    color: tuple[int, int, int] = (90, 255, 110)
    brightness: int = 100       # 0..100 %
    stick: StickConfig = field(default_factory=StickConfig)
    match: list[str] = field(default_factory=list)
    keys: dict[str, dict] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "color": list(self.color),
            "brightness": self.brightness,
            "stick": self.stick.to_dict(),
            "match": list(self.match),
            "keys": {k: dict(v) for k, v in self.keys.items()},
        }


@dataclass
class NotificationConfig:
    enabled: bool = True
    timeout: int = 6
    ignore_apps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "timeout": self.timeout, "ignore_apps": list(self.ignore_apps)}


@dataclass
class Config:
    default_profile: str = "default"
    lcd_screen: str = "stats"            # screen shown when the daemon starts
    screens: list[str] = field(default_factory=lambda: list(SCREENS))  # rotation order for ▲▼ / "next"
    lcd_invert: bool = False             # bright background, dark pixels
    screensaver_effect: str = "auto"
    prayer_city: str = "Cairo"
    clock_12h: bool = True
    record_source: str = "g13"
    m_slots: list[str] = field(default_factory=list)  # positional: M1, M2, M3 ("" = empty)
    notifications: NotificationConfig = field(default_factory=NotificationConfig)
    profiles: dict[str, Profile] = field(default_factory=dict)
    #: non-fatal problems found while loading (shown by CLI/GUI)
    warnings: list[str] = field(default_factory=list, compare=False)

    def slot_profiles(self) -> list[str | None]:
        """Profile assigned to M1, M2, M3 (None = empty slot). Always 3 entries."""
        slots: list[str | None] = [s if s in self.profiles else None for s in self.m_slots[:3]]
        if not any(slots):
            slots = list(self.profiles)[:3]
        return (slots + [None, None, None])[:3]

    def slot_of(self, name: str) -> int | None:
        """0..2 if ``name`` sits on M1..M3, else None."""
        slots = self.slot_profiles()
        return slots.index(name) if name in slots else None

    def set_slot(self, name: str, slot: int | None) -> None:
        """Put profile ``name`` on M(slot+1) (None removes it from every slot)."""
        slots = [s or "" for s in self.slot_profiles()]
        slots = ["" if s == name else s for s in slots]
        if slot is not None:
            slots[slot] = name
        self.m_slots = slots

    def rotation(self) -> list[str]:
        """Screens visited by ▲▼ / "next", in order (never empty)."""
        return [s for s in self.screens if s in SCREENS] or list(SCREENS)

    def to_dict(self) -> dict:
        return {
            "general": {
                "default_profile": self.default_profile,
                "lcd_screen": self.lcd_screen,
                "screens": list(self.screens),
                "lcd_invert": self.lcd_invert,
                "screensaver_effect": self.screensaver_effect,
                "prayer_city": self.prayer_city,
                "clock_12h": self.clock_12h,
                "record_source": self.record_source,
                "m_slots": list(self.m_slots),
            },
            "notifications": self.notifications.to_dict(),
            "profiles": {n: p.to_dict() for n, p in self.profiles.items()},
        }


# --------------------------------------------------------------------------
# validation
# --------------------------------------------------------------------------

def validate_binding(b: dict) -> list[str]:
    """Return a list of human-readable problems with a binding dict (empty = ok)."""
    errs: list[str] = []
    if not isinstance(b, dict):
        return ["binding must be a table"]
    t = b.get("type")
    if t not in BINDING_TYPES:
        return [f"unknown binding type {t!r} (expected one of {', '.join(BINDING_TYPES)})"]
    if t == "key":
        if not isinstance(b.get("keys"), str):
            errs.append("key binding needs a 'keys' string")
        else:
            try:
                K.parse_combo(b["keys"])
            except K.KeyNameError as e:
                errs.append(str(e))
    elif t == "text":
        txt = b.get("text")
        if not isinstance(txt, str) or not txt:
            errs.append("text binding needs non-empty 'text'")
        else:
            bad = sorted({c for c in txt if K.char_to_key(c) is None})
            if bad:
                errs.append(f"untypeable characters (US layout): {''.join(bad)!r}")
    elif t == "cmd":
        if not isinstance(b.get("cmd"), str) or not b["cmd"].strip():
            errs.append("cmd binding needs non-empty 'cmd'")
    elif t == "macro":
        steps = b.get("steps")
        if not isinstance(steps, list) or not steps:
            errs.append("macro needs a non-empty 'steps' list")
        else:
            for i, s in enumerate(steps):
                errs.extend(f"step {i + 1}: {e}" for e in validate_step(s))
        if b.get("repeat", "once") not in MACRO_REPEAT:
            errs.append(f"repeat must be one of {', '.join(MACRO_REPEAT)}")
    elif t == "profile":
        if not isinstance(b.get("name"), str) or not b["name"]:
            errs.append("profile binding needs 'name' (or 'next')")
    elif t == "lcd":
        scr = b.get("screen")
        if scr not in LCD_TARGETS:
            errs.append(f"lcd 'screen' must be one of {', '.join(LCD_TARGETS)}")
    return errs


def validate_step(s) -> list[str]:
    if not isinstance(s, list) or len(s) != 2:
        return ["must be [op, arg]"]
    op, arg = s
    if op not in MACRO_OPS:
        return [f"unknown op {op!r}"]
    if op == "sleep":
        if (isinstance(arg, bool) or not isinstance(arg, (int, float))
                or not math.isfinite(arg) or arg < 0):
            return ["sleep needs a non-negative number of ms"]
    elif op == "text":
        if not isinstance(arg, str):
            return ["text needs a string"]
    else:
        try:
            K.parse_combo(str(arg))
        except K.KeyNameError as e:
            return [str(e)]
    return []


def _color(v, where: str) -> tuple[int, int, int]:
    if (not isinstance(v, list) or len(v) != 3
            or not all(isinstance(c, int) and 0 <= c <= 255 for c in v)):
        raise ConfigError(f"{where}: color must be [r, g, b] with 0-255 ints")
    return tuple(v)  # type: ignore[return-value]


def _int(v, where: str) -> int:
    if isinstance(v, bool):
        raise ConfigError(f"{where} must be a number")
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        raise ConfigError(f"{where} must be a number") from None


def _float(v, where: str) -> float:
    if isinstance(v, bool):
        raise ConfigError(f"{where} must be a number")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"{where} must be a number") from None
    if not math.isfinite(f):
        raise ConfigError(f"{where} must be a finite number")
    return f


def _table(v, where: str) -> dict:
    if not isinstance(v, dict):
        raise ConfigError(f"{where} must be a table")
    return v


def _str_list(v, where: str) -> list[str]:
    if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) for x in v):
        raise ConfigError(f"{where} must be a list of strings")
    return list(v)


def _str(v, where: str) -> str:
    if not isinstance(v, str):
        raise ConfigError(f"{where} must be a string")
    return v


def _stick(d: dict, where: str) -> StickConfig:
    if not isinstance(d, dict):
        raise ConfigError(f"{where}: stick must be a table")
    dflt = StickConfig()
    s = StickConfig(
        mode=d.get("mode", dflt.mode),
        deadzone=_int(d.get("deadzone", dflt.deadzone), f"{where}.stick.deadzone"),
        speed=_float(d.get("speed", dflt.speed), f"{where}.stick.speed"),
        accel=_float(d.get("accel", dflt.accel), f"{where}.stick.accel"),
        keys=d.get("keys"),
    )
    if s.mode not in STICK_MODES:
        raise ConfigError(f"{where}: stick mode must be one of {', '.join(STICK_MODES)}")
    if not 0 <= s.deadzone <= 90:
        raise ConfigError(f"{where}: deadzone must be 0-90")
    if s.speed <= 0:
        raise ConfigError(f"{where}: stick speed must be > 0")
    if s.accel <= 0:
        raise ConfigError(f"{where}: stick accel must be > 0")
    if s.keys is not None:
        if not isinstance(s.keys, list) or len(s.keys) != 4:
            raise ConfigError(f"{where}: stick keys must be [up, left, down, right]")
        for k in s.keys:
            if not isinstance(k, str):
                raise ConfigError(f"{where}: stick keys must be strings")
            try:
                K.parse_combo(k)
            except K.KeyNameError as e:
                raise ConfigError(f"{where}: {e}") from None
        s.keys = list(s.keys)
    return s


def from_dict(data: dict) -> Config:
    """Build a Config from parsed TOML. Raises ConfigError on structural problems;
    individual broken key bindings are dropped and reported in ``warnings``."""
    try:
        return _from_dict(data)
    except ConfigError:
        raise
    except (TypeError, ValueError, AttributeError, KeyError) as e:  # anything we failed to type-check
        raise ConfigError(f"invalid config: {e}") from None


def _from_dict(data: dict) -> Config:
    data = _table(data, "config")
    g = _table(data.get("general", {}), "[general]")
    n = _table(data.get("notifications", {}), "[notifications]")
    profiles = data.get("profiles", {})
    if "lcd_invert" in g:
        lcd_invert = bool(g["lcd_invert"])
    else:  # older configs stored polarity per profile; keep the default profile's choice
        dp = profiles.get(g.get("default_profile", "default"), {}) if isinstance(profiles, dict) else {}
        lcd_invert = bool(dp.get("lcd_invert", False)) if isinstance(dp, dict) else False
    cfg = Config(
        default_profile=_str(g.get("default_profile", "default"), "general.default_profile"),
        lcd_screen=_str(g.get("lcd_screen", "stats"), "general.lcd_screen"),
        screens=_rotation(_str_list(g.get("screens", SCREENS), "general.screens")),
        lcd_invert=lcd_invert,
        screensaver_effect=_str(g.get("screensaver_effect", "auto"), "general.screensaver_effect"),
        prayer_city=str(g.get("prayer_city", "Cairo")),
        clock_12h=bool(g.get("clock_12h", True)),
        record_source=_str(g.get("record_source", "g13"), "general.record_source"),
        m_slots=_str_list(g.get("m_slots", []), "general.m_slots"),
        notifications=NotificationConfig(
            enabled=bool(n.get("enabled", True)),
            timeout=max(0, _int(n.get("timeout", 6), "notifications.timeout")),
            ignore_apps=_str_list(n.get("ignore_apps", []), "notifications.ignore_apps"),
        ),
    )
    if cfg.lcd_screen not in SCREENS:
        raise ConfigError(f"general.lcd_screen must be one of {', '.join(SCREENS)}")
    for scr in cfg.screens:
        if scr not in SCREENS:
            cfg.warnings.append(f"general.screens: unknown screen {scr!r} (ignored)")
    cfg.screens = [scr for scr in cfg.screens if scr in SCREENS] or list(SCREENS)
    if cfg.screensaver_effect not in SCREENSAVER_EFFECTS:
        raise ConfigError(f"general.screensaver_effect must be one of {', '.join(SCREENSAVER_EFFECTS)}")
    if cfg.record_source not in ("g13", "all_keyboards"):
        raise ConfigError("general.record_source must be 'g13' or 'all_keyboards'")

    if not isinstance(profiles, dict) or not profiles:
        raise ConfigError("at least one [profiles.<name>] table is required")
    for name, p in profiles.items():
        where = f"profiles.{name}"
        if not isinstance(name, str) or not name:
            raise ConfigError(f"{where}: profile names must be non-empty strings")
        if not isinstance(p, dict):
            raise ConfigError(f"{where} must be a table")
        prof = Profile(
            name=name,
            color=_color(p.get("color", [90, 255, 110]), where),
            brightness=max(0, min(100, _int(p.get("brightness", 100), f"{where}.brightness"))),
            stick=_stick(p.get("stick", {}), where),
            match=_str_list(p.get("match", []), f"{where}.match"),
        )
        for pat in prof.match:
            try:
                re.compile(pat[6:] if pat.startswith("title:") else pat)
            except re.error as e:
                raise ConfigError(f"{where}.match: bad regex {pat!r}: {e}") from None
        for key, b in _table(p.get("keys", {}), f"{where}.keys").items():
            if key not in K.BINDABLE:
                cfg.warnings.append(f"{where}.keys.{key}: not a bindable key (ignored)")
                continue
            errs = validate_binding(b)
            if errs:
                cfg.warnings.append(f"{where}.keys.{key}: {'; '.join(errs)} (ignored)")
                continue
            prof.keys[key] = dict(b)
        cfg.profiles[name] = prof

    if cfg.default_profile not in cfg.profiles:
        cfg.warnings.append(f"default_profile {cfg.default_profile!r} not found; using first profile")
        cfg.default_profile = next(iter(cfg.profiles))
    for s in cfg.m_slots:
        if s and s not in cfg.profiles:
            cfg.warnings.append(f"m_slots: unknown profile {s!r}")
    return cfg


# --------------------------------------------------------------------------
# TOML writing
# --------------------------------------------------------------------------

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def _tstr(v: str) -> str:
    """TOML basic string. json.dumps is close, but must not emit surrogate-pair
    escapes (\\ud83d...: invalid TOML) nor leave DEL unescaped."""
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def _key(k: str) -> str:
    return k if _BARE_KEY.match(k) else _tstr(k)


def _val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, str):
        return _tstr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_val(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_val(x)}" for k, x in v.items()) + " }" if v else "{}"
    raise TypeError(f"cannot serialise {type(v).__name__}")


HEADER = """\
# g13ctl configuration — see README.md for every option.
# This file is rewritten by the GUI / macro recorder; comments here will not survive.
#
# Binding types (per key under [profiles.<name>.keys]):
#   G1 = { type = "key", keys = "ctrl+shift+t" }          # held while the G-key is held
#   G2 = { type = "text", text = "hello" }                # typed (US layout)
#   G3 = { type = "cmd", cmd = "omarchy-launch-browser" }  # run via sh -c
#   G4 = { type = "macro", steps = [["tap", "ctrl+s"], ["sleep", 50], ["text", "ok"]], repeat = "once" }
#   G5 = { type = "profile", name = "gaming" }            # or "next"
#   L1 = { type = "lcd", screen = "stats" }               # any screen, or next|prev|dismiss
# Bindable keys: G1-G22, L1-L5, STICK_LEFT, STICK_DOWN, STICK_PRESS.
# M1-M3 select the profiles in general.m_slots, MR records macros, LIGHT toggles the backlight.
#
# Thumbstick (per profile): stick = { mode = "lcd" | "mouse" | "wasd" | "arrows" | "none" }
#   lcd = the stick drives the LCD on every screen: up/down switch screen,
#         left/right move the selection, clicking the stick selects (STICK_PRESS is
#         reserved for that while in lcd mode). Any other mode leaves the LCD alone.

"""


def dumps(cfg: Config) -> str:
    d = cfg.to_dict()
    out = [HEADER]
    for section in ("general", "notifications"):
        out.append(f"[{section}]")
        out.extend(f"{_key(k)} = {_val(v)}" for k, v in d[section].items())
        out.append("")
    for name, p in d["profiles"].items():
        out.append(f"[profiles.{_key(name)}]")
        for k in ("color", "brightness", "stick", "match"):
            out.append(f"{k} = {_val(p[k])}")
        out.append("")
        out.append(f"[profiles.{_key(name)}.keys]")
        order = {k: i for i, k in enumerate(K.BINDABLE)}
        for k in sorted(p["keys"], key=lambda x: order.get(x, 999)):
            out.append(f"{_key(k)} = {_val(p['keys'][k])}")
        out.append("")
    return "\n".join(out)


def loads(text: str) -> Config:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"TOML syntax error: {e}") from None
    return from_dict(data)


def load(path: Path = CONFIG_PATH) -> Config:
    """Load config, creating the default file on first run."""
    if not path.exists():
        cfg = default_config()
        save(cfg, path)
        return cfg
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path}: not valid UTF-8 ({e})") from None
    return loads(text)


def save(cfg: Config, path: Path = CONFIG_PATH) -> None:
    try:
        text = dumps(cfg)
    except TypeError as e:  # e.g. None / objects smuggled into a binding dict
        raise ConfigError(f"cannot save config: {e}") from None
    loads(text)  # never write something we can't read back
    path.parent.mkdir(parents=True, exist_ok=True)
    # unique temp name: the daemon, CLI and GUI may all save concurrently
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        except OSError:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------
# defaults
# --------------------------------------------------------------------------

def default_lcd_keys() -> dict[str, dict]:
    return {
        "L1": {"type": "lcd", "screen": "stats"},
        "L2": {"type": "lcd", "screen": "clock"},
        "L3": {"type": "lcd", "screen": "media"},
        "L4": {"type": "lcd", "screen": "pomodoro"},
        "L5": {"type": "lcd", "screen": "dismiss"},
    }


def default_config() -> Config:
    desktop = Profile(
        name="default",
        color=(90, 255, 110),
        stick=StickConfig(mode="lcd"),
        keys={
            "G1": {"type": "key", "keys": "super+1"},
            "G2": {"type": "key", "keys": "super+2"},
            "G3": {"type": "key", "keys": "super+3"},
            "G4": {"type": "key", "keys": "super+4"},
            "G5": {"type": "key", "keys": "super+5"},
            "G8": {"type": "key", "keys": "ctrl+c"},
            "G9": {"type": "key", "keys": "ctrl+v"},
            "G10": {"type": "key", "keys": "ctrl+z"},
            "G11": {"type": "key", "keys": "ctrl+shift+z"},
            "G15": {"type": "key", "keys": "super+return"},
            "G16": {"type": "key", "keys": "super+w"},
            "G20": {"type": "key", "keys": "playpause"},
            "G21": {"type": "key", "keys": "volumedown"},
            "G22": {"type": "key", "keys": "volumeup"},
            "STICK_LEFT": {"type": "key", "keys": "enter"},
            "STICK_DOWN": {"type": "key", "keys": "esc"},
            **default_lcd_keys(),
        },
    )
    gaming = Profile(
        name="gaming",
        color=(255, 40, 40),
        stick=StickConfig(mode="wasd", deadzone=30),
        keys={
            **{f"G{i}": {"type": "key", "keys": str(i)} for i in range(1, 8)},
            "G8": {"type": "key", "keys": "tab"},
            "G9": {"type": "key", "keys": "q"},
            "G10": {"type": "key", "keys": "w"},
            "G11": {"type": "key", "keys": "e"},
            "G12": {"type": "key", "keys": "r"},
            "G13": {"type": "key", "keys": "t"},
            "G14": {"type": "key", "keys": "g"},
            "G15": {"type": "key", "keys": "shift"},
            "G16": {"type": "key", "keys": "a"},
            "G17": {"type": "key", "keys": "s"},
            "G18": {"type": "key", "keys": "d"},
            "G19": {"type": "key", "keys": "f"},
            "G20": {"type": "key", "keys": "ctrl"},
            "G21": {"type": "key", "keys": "c"},
            "G22": {"type": "key", "keys": "space"},
            "STICK_LEFT": {"type": "key", "keys": "space"},
            "STICK_DOWN": {"type": "key", "keys": "ctrl"},
            "STICK_PRESS": {"type": "key", "keys": "shift"},
            **default_lcd_keys(),
        },
    )
    work = Profile(
        name="work",
        color=(60, 120, 255),
        stick=StickConfig(mode="arrows"),
        keys={
            "G1": {"type": "key", "keys": "ctrl+t"},
            "G2": {"type": "key", "keys": "ctrl+w"},
            "G3": {"type": "key", "keys": "ctrl+shift+t"},
            "G8": {"type": "key", "keys": "ctrl+c"},
            "G9": {"type": "key", "keys": "ctrl+v"},
            "G10": {"type": "key", "keys": "ctrl+x"},
            "G11": {"type": "key", "keys": "ctrl+s"},
            "G15": {"type": "key", "keys": "super+space"},
            "G16": {"type": "cmd", "cmd": "notify-send g13ctl 'hello from the G13'"},
            "STICK_LEFT": {"type": "key", "keys": "enter"},
            "STICK_DOWN": {"type": "key", "keys": "esc"},
            "STICK_PRESS": {"type": "key", "keys": "space"},
            **default_lcd_keys(),
        },
    )
    return Config(
        default_profile="default",
        m_slots=["default", "gaming", "work"],
        profiles={"default": desktop, "gaming": gaming, "work": work},
    )
