"""State and actions behind the QML window.

The GUI is a pure front-end: it edits ``config.toml`` and talks to ``g13ctld``
over its unix socket. It never opens the G13 itself, so the GUI and the daemon
can no longer fight over the hardware. When the daemon is not running, the
window says so, offers to start it, and still lets the user edit every setting;
the LCD preview is then rendered locally.

Socket work runs on two background threads (one event subscription, one
request queue) so a slow or hung daemon never freezes the window.
"""

from __future__ import annotations

import base64
import copy
import logging
import queue
import shutil
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QByteArray,
    QFileSystemWatcher,
    QObject,
    QProcess,
    QTimer,
    Signal,
    Slot,
)

from .. import config, ipc, keys as K, stats
from ..lcd.screens import ProfileInfo, ScreenManager
from ..notifications import Notification

log = logging.getLogger(__name__)

SCREEN_LABELS = {
    "stats": "System",
    "clock": "Clock",
    "media": "Media",
    "profile": "Profile",
    "pomodoro": "Pomodoro",
    "prayers": "Prayers",
    "screensaver": "Screensaver",
}
LCD_TARGET_LABELS = {**SCREEN_LABELS, "next": "Next screen", "prev": "Previous screen", "dismiss": "Dismiss alert"}
EFFECT_LABELS = {
    "auto": "Cycle all",
    "samurai": "Vagabond (all scenes)",
    "musashi_field": "Musashi — field",
    "musashi_rain": "Musashi — rain",
    "musashi_zen": "Musashi — zen",
    "rain": "Matrix rain",
    "scan": "Laser scan",
    "wave": "Star wave",
    "swarm": "Swarm",
    "bounce": "Bounce",
}
TYPE_LABELS = {
    "none": "Unbound",
    "key": "Keys",
    "text": "Text",
    "cmd": "Command",
    "macro": "Macro",
    "profile": "Profile",
    "lcd": "LCD",
}
KEY_PRESETS = [
    {"group": "Mouse", "items": [
        ["Left click", "mouse_left"], ["Right click", "mouse_right"], ["Middle click", "mouse_middle"],
        ["Back", "mouse_side"], ["Forward", "mouse_extra"],
    ]},
    {"group": "Media", "items": [
        ["Play / pause", "playpause"], ["Next", "nextsong"], ["Previous", "previoussong"],
        ["Volume +", "volumeup"], ["Volume −", "volumedown"], ["Mute", "mute"],
    ]},
    {"group": "Editing", "items": [
        ["Copy", "ctrl+c"], ["Paste", "ctrl+v"], ["Cut", "ctrl+x"], ["Undo", "ctrl+z"],
        ["Redo", "ctrl+shift+z"], ["Save", "ctrl+s"], ["Select all", "ctrl+a"],
    ]},
    {"group": "Desktop", "items": [
        ["Workspace 1", "super+1"], ["Workspace 2", "super+2"], ["Workspace 3", "super+3"],
        ["Terminal", "super+return"], ["Close window", "super+w"], ["Screenshot", "print"],
    ]},
]
CMD_PRESETS = [
    ["Browser", "omarchy-launch-browser"],
    ["Terminal", "uwsm-app -- xdg-terminal-exec"],
    ["App launcher", "omarchy-launch-walker"],
    ["btop", "omarchy-launch-or-focus-tui btop"],
    ["Toggle float", "hyprctl dispatch togglefloating"],
    ["Fullscreen", "hyprctl dispatch fullscreen 1"],
    ["Next LCD screen", "g13ctl screen next"],
]
COLOR_PRESETS = ["#5aff6e", "#ff2a38", "#00e5ff", "#ffb300", "#b955ff", "#468cff", "#ff5fb4", "#ffffff"]

MOD_KEYS = {
    "leftctrl": "ctrl", "rightctrl": "ctrl", "leftshift": "shift", "rightshift": "shift",
    "leftalt": "alt", "rightalt": "altgr", "leftmeta": "super", "rightmeta": "super",
}
# Qt.KeyboardModifier flags
QT_SHIFT, QT_CTRL, QT_ALT, QT_META = 0x02000000, 0x04000000, 0x08000000, 0x10000000
# Fallback for platforms that do not give evdev scancodes (Qt.Key -> name)
QT_KEY_NAMES = {
    0x01000000: "esc", 0x01000001: "tab", 0x01000002: "tab", 0x01000003: "backspace",
    0x01000004: "enter", 0x01000005: "kpenter", 0x01000006: "insert", 0x01000007: "delete",
    0x01000009: "print", 0x01000010: "home", 0x01000011: "end", 0x01000012: "left",
    0x01000013: "up", 0x01000014: "right", 0x01000015: "down", 0x01000016: "pageup",
    0x01000017: "pagedown", 0x01000020: "shift", 0x01000021: "ctrl", 0x01000022: "super",
    0x01000023: "alt", 0x20: "space",
}


def _pretty_combo(combo: str) -> str:
    special = {
        "mouse_left": "LMB", "mouse_right": "RMB", "mouse_middle": "MMB", "mouse_side": "M4",
        "mouse_extra": "M5", "playpause": "Play", "nextsong": "Next", "previoussong": "Prev",
        "volumeup": "Vol+", "volumedown": "Vol−", "mute": "Mute", "return": "Enter",
        "enter": "Enter", "space": "Space", "super": "Super", "ctrl": "Ctrl", "shift": "Shift",
        "alt": "Alt", "esc": "Esc", "tab": "Tab", "backspace": "Bksp", "delete": "Del",
        "up": "↑", "down": "↓", "left": "←", "right": "→", "print": "PrtSc",
    }
    parts = []
    for p in combo.split("+"):
        p = p.strip()
        q = special.get(p.lower())
        parts.append(q if q else (p.upper() if len(p) <= 3 else p.capitalize()))
    # zero-width space after "+" lets long combos wrap between keys, not mid-word
    return "+\u200b".join(parts)


def short_label(spec: dict | None) -> str:
    """Compact text for a key cap."""
    if not spec:
        return ""
    t = spec.get("type")
    if t == "key":
        return _pretty_combo(str(spec.get("keys", "")))
    if t == "text":
        return f"“{spec.get('text', '')}”"
    if t == "cmd":
        first = str(spec.get("cmd", "")).split()
        word = first[0] if first else ""
        if word in ("uwsm-app", "hyprctl", "sh", "bash") and len(first) > 2:
            word = " ".join(first[1:3]).replace("--", "").strip()
        return "$ " + word.rsplit("/", 1)[-1].replace("omarchy-launch-", "")
    if t == "macro":
        return f"Macro · {len(spec.get('steps', []))}"
    if t == "profile":
        return f"→ {spec.get('name', '')}"
    if t == "lcd":
        return {"next": "Next ▸", "prev": "◂ Prev", "dismiss": "Dismiss"}.get(
            spec.get("screen", ""), SCREEN_LABELS.get(spec.get("screen", ""), spec.get("screen", "")))
    return ""


def combo_from_key(scancode: int, qt_key: int, modifiers: int) -> str:
    """Build a binding combo from a key press. Uses the evdev code behind the
    XKB keycode (scancode - 8) so it does not depend on the keyboard layout."""
    name = K.OUT_CODE_TO_NAME.get(scancode - 8) if scancode >= 8 else None
    if name is None:
        if 0x41 <= qt_key <= 0x5A or 0x30 <= qt_key <= 0x39:
            name = chr(qt_key).lower()
        elif 0x01000030 <= qt_key <= 0x01000047:
            name = f"f{qt_key - 0x01000030 + 1}"
        else:
            name = QT_KEY_NAMES.get(qt_key)
    if name is None:
        return ""
    base = MOD_KEYS.get(name)
    mods = []
    if modifiers & QT_CTRL and base != "ctrl":
        mods.append("ctrl")
    if modifiers & QT_SHIFT and base != "shift":
        mods.append("shift")
    if modifiers & QT_ALT and base not in ("alt", "altgr"):
        mods.append("alt")
    if modifiers & QT_META and base != "super":
        mods.append("super")
    key = base or name
    return "+".join(mods + [key])


# --------------------------------------------------------------------------
# background socket threads
# --------------------------------------------------------------------------

class _Bridge(QObject):
    """Lives on the GUI thread; signals emitted from worker threads are queued."""
    status = Signal(object)
    event = Signal(object)
    offline = Signal()
    reply = Signal(str, object)


class _EventThread(threading.Thread):
    def __init__(self, bridge: _Bridge):
        super().__init__(daemon=True, name="g13ctl-events")
        self.bridge = bridge
        self.stop = False
        self.client: ipc.Client | None = None

    def run(self) -> None:
        was_online = None
        while not self.stop:
            try:
                with ipc.Client(timeout=3.0) as c:
                    self.client = c
                    st = c.request("status")
                    fr = c.request("lcd_frame")
                    self.bridge.status.emit(st)
                    if fr.get("bits"):
                        self.bridge.event.emit({"event": "lcd", "bits": fr["bits"]})
                    was_online = True
                    for ev in c.events():
                        if self.stop:
                            break
                        self.bridge.event.emit(ev)
            except Exception:  # noqa: BLE001 — any socket problem means "offline"
                if was_online is not False:
                    self.bridge.offline.emit()
                was_online = False
            finally:
                self.client = None
            for _ in range(15):
                if self.stop:
                    return
                time.sleep(0.1)


class _RequestThread(threading.Thread):
    def __init__(self, bridge: _Bridge):
        super().__init__(daemon=True, name="g13ctl-requests")
        self.bridge = bridge
        self.q: queue.Queue = queue.Queue()

    def send(self, tag: str, cmd: str, **args) -> None:
        self.q.put((tag, cmd, args))

    def run(self) -> None:
        client: ipc.Client | None = None
        while True:
            tag, cmd, args = self.q.get()
            if cmd is None:
                return
            for attempt in (1, 2):
                try:
                    if client is None:
                        client = ipc.Client(timeout=4.0)
                    res = client.request(cmd, **args)
                    break
                except ipc.DaemonNotRunning:
                    if client:
                        client.close()
                    client = None
                    res = {"ok": False, "offline": True, "error": "g13ctld is not running"}
                    if attempt == 1:
                        continue  # the connection may simply have gone stale
                except Exception as e:  # noqa: BLE001
                    if client:
                        client.close()
                    client = None
                    res = {"ok": False, "error": str(e)}
                    if attempt == 1:
                        continue
            if tag:
                self.bridge.reply.emit(tag, res)


# --------------------------------------------------------------------------
# backend
# --------------------------------------------------------------------------

class Backend(QObject):
    stateChanged = Signal()
    configChanged = Signal()
    liveChanged = Signal()
    frameChanged = Signal()
    toast = Signal(str, bool)          # message, isError
    keyPressedOnDevice = Signal(str)   # for "follow G13"

    def __init__(self, config_path: Path = config.CONFIG_PATH, connect: bool = True, parent=None):
        super().__init__(parent)
        self._path = Path(config_path)
        self._load_error = ""
        self._last_written = ""
        try:
            self.cfg = config.load(self._path)
        except config.ConfigError as e:
            self._load_error = str(e)
            self.cfg = config.default_config()
        self._edit = self.cfg.default_profile
        # live daemon state
        self._online = False
        self._ever_checked = False
        self._connected = False
        self._active = self.cfg.default_profile
        self._auto = False
        self._screen = self.cfg.lcd_screen
        self._recording = "idle"
        self._backlight = True
        self._uinput = True
        self._output_problem = ""
        self._daemon_cfg_error = ""
        self._pressed: set[str] = set()
        self._stick = (0.0, 0.0)
        self._frame = QByteArray(bytes(20 * 43))
        self._starting = False
        self._user_picked = False

        # offline preview
        self._local = ScreenManager(
            screen=self.cfg.lcd_screen,
            notif_timeout=float(self.cfg.notifications.timeout),
            clock_12h=self.cfg.clock_12h,
            screensaver_effect=self.cfg.screensaver_effect,
            prayer_city=self.cfg.prayer_city,
            rotation=self.cfg.rotation(),
        )
        self._local_stats = stats.Stats()
        self._last_stats = 0.0
        self._preview = QTimer(self, interval=100)
        self._preview.timeout.connect(self._render_local)

        # debounced save for sliders and text fields
        self._save_timer = QTimer(self, singleShot=True, interval=450)
        self._save_timer.timeout.connect(self._commit_now)

        # follow external edits (CLI --save, macro recorder, hand edits)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_file_changed)
        self._watcher.directoryChanged.connect(self._on_file_changed)
        self._file_timer = QTimer(self, singleShot=True, interval=200)
        self._file_timer.timeout.connect(self._reload_from_disk)
        self._arm_watcher()

        self._bridge = _Bridge(self)
        self._bridge.status.connect(self._on_status)
        self._bridge.event.connect(self._on_event)
        self._bridge.offline.connect(self._on_offline)
        self._bridge.reply.connect(self._on_reply)
        self._events: _EventThread | None = None
        self._requests: _RequestThread | None = None
        if connect:
            self._events = _EventThread(self._bridge)
            self._requests = _RequestThread(self._bridge)
            self._events.start()
            self._requests.start()
        self._preview.start()

    def shutdown(self) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._commit_now()
        if self._events:
            self._events.stop = True
            c = self._events.client
            if c:
                c.close()
        if self._requests:
            self._requests.q.put(("", None, {}))

    # ======================================================================
    # daemon link
    # ======================================================================
    def _send(self, cmd: str, tag: str = "", **args) -> None:
        if self._requests:
            self._requests.send(tag, cmd, **args)

    @Slot(object)
    def _on_status(self, st: dict) -> None:
        self._online = True
        self._ever_checked = True
        self._starting = False
        self._connected = bool(st.get("connected"))
        self._active = st.get("profile") or self._active
        if not self._user_picked and self._active in self.cfg.profiles and self._active != self._edit:
            # first contact: show the profile that is actually live on the device
            self._edit = self._active
            self.configChanged.emit()
        self._auto = bool(st.get("auto_switched"))
        self._screen = st.get("screen") or self._screen
        self._recording = st.get("recording") or "idle"
        self._backlight = bool(st.get("backlight", True))
        self._uinput = bool(st.get("uinput", True))
        self._output_problem = str(st.get("output_problem") or ("" if self._uinput else "uinput_denied"))
        self._daemon_cfg_error = str(st.get("config_error") or "")
        self._preview.stop()
        self.stateChanged.emit()

    @Slot()
    def _on_offline(self) -> None:
        self._online = False
        self._ever_checked = True
        self._connected = False
        self._pressed.clear()
        self._stick = (0.0, 0.0)
        if not self._preview.isActive():
            self._preview.start()
        self.stateChanged.emit()
        self.liveChanged.emit()

    @Slot(object)
    def _on_event(self, ev: dict) -> None:
        t = ev.get("event")
        if t == "lcd":
            try:
                self._frame = QByteArray(base64.b64decode(ev["bits"]))
            except (ValueError, KeyError, TypeError):
                return
            self.frameChanged.emit()
        elif t == "key":
            k = str(ev.get("key"))
            if ev.get("pressed"):
                self._pressed.add(k)
                self.keyPressedOnDevice.emit(k)
            else:
                self._pressed.discard(k)
            self.liveChanged.emit()
        elif t == "stick":
            self._stick = (float(ev.get("x", 0.0)), float(ev.get("y", 0.0)))
            self.liveChanged.emit()
        elif t == "screen":
            self._screen = str(ev.get("screen"))
            self.stateChanged.emit()
        elif t == "profile":
            self._active = str(ev.get("profile"))
            self._auto = bool(ev.get("auto"))
            self.stateChanged.emit()
        elif t == "device":
            self._connected = bool(ev.get("connected"))
            if not self._connected:
                self._pressed.clear()
                self.liveChanged.emit()
            self.stateChanged.emit()
        elif t == "macro_saved":
            self._reload_from_disk()
            self.toast.emit(f"Macro recorded on {ev.get('key')}", False)

    @Slot(str, object)
    def _on_reply(self, tag: str, res: dict) -> None:
        if tag == "reload":
            if res.get("ok") and self._daemon_cfg_error:
                self._daemon_cfg_error = ""
                self.stateChanged.emit()
            if res.get("ok"):
                warns = res.get("warnings") or []
                if warns and warns != self.cfg.warnings:
                    self.toast.emit(str(warns[0]), True)
        elif tag == "screen" and res.get("ok"):
            self._screen = str(res.get("screen", self._screen))
            self.stateChanged.emit()
        elif tag == "user" and not res.get("ok") and not res.get("offline"):
            self.toast.emit(str(res.get("error", "Request failed")), True)

    # ======================================================================
    # config persistence
    # ======================================================================
    def _arm_watcher(self) -> None:
        paths = self._watcher.files() + self._watcher.directories()
        if paths:
            self._watcher.removePaths(paths)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._watcher.addPath(str(self._path.parent))
        if self._path.exists():
            self._watcher.addPath(str(self._path))

    def _on_file_changed(self, *_):
        self._file_timer.start()

    def _reload_from_disk(self) -> None:
        self._arm_watcher()
        try:
            text = self._path.read_text()
        except OSError:
            return
        if text == self._last_written:
            return
        if self._save_timer.isActive():
            # our own pending edit wins; it will be written in a moment
            return
        try:
            cfg = config.loads(text)
        except config.ConfigError as e:
            self._load_error = str(e)
            self.configChanged.emit()
            return
        self._load_error = ""
        self._last_written = text
        self.cfg = cfg
        if self._edit not in cfg.profiles:
            self._edit = cfg.default_profile
        self._sync_local()
        self.configChanged.emit()

    def _commit(self, delay: bool = False) -> None:
        """Persist the config. Sliders and text fields pass ``delay`` so typing
        or dragging writes once, after the user pauses."""
        self.configChanged.emit()
        self._sync_local()
        if delay:
            self._save_timer.start()
        else:
            self._save_timer.stop()
            self._commit_now()

    def _commit_now(self) -> None:
        try:
            text = config.dumps(self.cfg)
            config.loads(text)
        except (config.ConfigError, TypeError) as e:
            self.toast.emit(f"Not saved: {e}", True)
            return
        try:
            config.save(self.cfg, self._path)
        except OSError as e:
            self.toast.emit(f"Could not write {self._path}: {e.strerror}", True)
            return
        self._last_written = text
        self._load_error = ""
        self._arm_watcher()
        self._send("reload", tag="reload", quiet=True)

    def _sync_local(self) -> None:
        s = self._local
        s.rotation = self.cfg.rotation()
        s.clock_12h = self.cfg.clock_12h
        s.notif_timeout = float(self.cfg.notifications.timeout)
        s.screensaver_effect = self.cfg.screensaver_effect
        s.prayers.set_city(self.cfg.prayer_city)

    # ======================================================================
    # offline preview
    # ======================================================================
    def _render_local(self) -> None:
        if self._online:
            self._preview.stop()
            return
        now = time.monotonic()
        try:
            if now - self._last_stats >= 1.0:
                self._local.stats = self._local_stats.sample()
                self._last_stats = now
            name = self._edit
            prof = self.cfg.profiles.get(name)
            self._local.profile = ProfileInfo(
                name=name,
                slot=self.cfg.slot_of(name),
                slots=self.cfg.slot_profiles(),
                stick_mode=prof.stick.mode if prof else "lcd",
            )
            self._local.tick(now)
            c = self._local.render(now=now)
            if self.cfg.lcd_invert:
                c.invert(0, 0, c.w, c.h)
            self._frame = QByteArray(c.to_bits())
            self._screen = self._local.screen
        except Exception:  # noqa: BLE001 — a broken frame must not kill the timer
            log.exception("local LCD preview failed")
            return
        self._preview.setInterval(60 if self._local.needs_fast_refresh else 250)
        self.frameChanged.emit()

    # ======================================================================
    # properties: constants
    # ======================================================================
    @Property("QVariantList", constant=True)
    def screens(self):
        return [{"id": s, "label": SCREEN_LABELS[s]} for s in config.SCREENS]

    @Property("QVariantList", constant=True)
    def lcdTargets(self):
        return [{"id": s, "label": LCD_TARGET_LABELS[s]} for s in config.LCD_TARGETS]

    @Property("QVariantList", constant=True)
    def effects(self):
        return [{"id": e, "label": EFFECT_LABELS.get(e, e)} for e in config.SCREENSAVER_EFFECTS]

    @Property("QVariantList", constant=True)
    def cities(self):
        return list(config.PRAYER_CITIES)

    @Property("QVariantList", constant=True)
    def stickModes(self):
        return [{"id": m, "label": config.STICK_MODE_LABELS[m]} for m in config.STICK_MODES]

    @Property("QVariantList", constant=True)
    def bindingTypes(self):
        return [{"id": t, "label": TYPE_LABELS[t]} for t in config.BINDING_TYPES]

    @Property("QVariantList", constant=True)
    def keyPresets(self):
        return KEY_PRESETS

    @Property("QVariantList", constant=True)
    def cmdPresets(self):
        return CMD_PRESETS

    @Property("QVariantList", constant=True)
    def colorPresets(self):
        return COLOR_PRESETS

    @Property("QVariantList", constant=True)
    def macroOps(self):
        return list(config.MACRO_OPS)

    @Property("QVariantList", constant=True)
    def macroRepeats(self):
        return list(config.MACRO_REPEAT)

    @Property(str, constant=True)
    def configPath(self):
        return str(self._path)

    # ======================================================================
    # properties: state
    # ======================================================================
    @Property(bool, notify=stateChanged)
    def online(self):
        return self._online

    @Property(bool, notify=stateChanged)
    def checked(self):
        return self._ever_checked

    @Property(bool, notify=stateChanged)
    def starting(self):
        return self._starting

    @Property(bool, notify=stateChanged)
    def connected(self):
        return self._connected

    @Property(str, notify=stateChanged)
    def activeProfile(self):
        return self._active

    @Property(bool, notify=stateChanged)
    def autoSwitched(self):
        return self._auto

    @Property(str, notify=stateChanged)
    def liveScreen(self):
        return self._screen

    @Property(str, notify=stateChanged)
    def recording(self):
        return self._recording

    @Property(bool, notify=stateChanged)
    def uinput(self):
        return self._uinput or not self._online

    @Property(str, notify=stateChanged)
    def outputProblem(self):
        return self._output_problem if self._online else ""

    @Property(str, notify=stateChanged)
    def daemonConfigError(self):
        return self._daemon_cfg_error if self._online else ""

    @Property(bool, notify=stateChanged)
    def backlight(self):
        return self._backlight

    @Property("QVariantList", notify=liveChanged)
    def pressedKeys(self):
        return sorted(self._pressed)

    @Property(float, notify=liveChanged)
    def stickX(self):
        return self._stick[0]

    @Property(float, notify=liveChanged)
    def stickY(self):
        return self._stick[1]

    @Property(QByteArray, notify=frameChanged)
    def frame(self):
        return self._frame

    # ======================================================================
    # properties: config
    # ======================================================================
    @Property(str, notify=configChanged)
    def loadError(self):
        return self._load_error

    @Property("QVariantList", notify=configChanged)
    def warnings(self):
        return list(self.cfg.warnings)

    @Property("QVariantList", notify=configChanged)
    def profileNames(self):
        return list(self.cfg.profiles)

    @Property("QVariantList", notify=configChanged)
    def profileList(self):
        out = []
        for n, p in self.cfg.profiles.items():
            slot = self.cfg.slot_of(n)
            out.append({
                "name": n,
                "color": "#%02x%02x%02x" % tuple(p.color),
                "slot": -1 if slot is None else slot,
                "isDefault": n == self.cfg.default_profile,
                "bound": len(p.keys),
                "stickMode": p.stick.mode,
            })
        return out

    @Property("QVariantList", notify=configChanged)
    def slots(self):
        return [s or "" for s in self.cfg.slot_profiles()]

    @Property(str, notify=configChanged)
    def editProfile(self):
        return self._edit

    @Property("QVariantMap", notify=configChanged)
    def profile(self):
        p = self.cfg.profiles[self._edit]
        slot = self.cfg.slot_of(self._edit)
        bindings = {}
        for k, spec in p.keys.items():
            bindings[k] = {
                "spec": copy.deepcopy(spec),
                "label": short_label(spec),
                "type": spec.get("type", "none"),
            }
        return {
            "name": p.name,
            "color": "#%02x%02x%02x" % tuple(p.color),
            "brightness": p.brightness,
            "stickMode": p.stick.mode,
            "deadzone": p.stick.deadzone,
            "speed": p.stick.speed,
            "accel": p.stick.accel,
            "match": ", ".join(p.match),
            "slot": -1 if slot is None else slot,
            "isDefault": self._edit == self.cfg.default_profile,
            "bindings": bindings,
        }

    @Property("QVariantMap", notify=configChanged)
    def general(self):
        c = self.cfg
        return {
            "lcdScreen": c.lcd_screen,
            "screens": list(c.rotation()),
            "lcdInvert": c.lcd_invert,
            "effect": c.screensaver_effect,
            "city": c.prayer_city,
            "clock12h": c.clock_12h,
            "recordSource": c.record_source,
            "notifyEnabled": c.notifications.enabled,
            "notifyTimeout": c.notifications.timeout,
            "ignoreApps": ", ".join(c.notifications.ignore_apps),
        }

    # ======================================================================
    # actions: profiles
    # ======================================================================
    @Slot(str)
    def selectProfile(self, name: str) -> None:
        if name in self.cfg.profiles and name != self._edit:
            self._user_picked = True
            self._edit = name
            self.configChanged.emit()

    @Slot(str)
    def activateProfile(self, name: str) -> None:
        if name not in self.cfg.profiles:
            return
        self.selectProfile(name)
        if self._online:
            self._send("set_profile", tag="user", name=name)
        else:
            self._active = name
            self.stateChanged.emit()

    @Slot(int)
    def activateSlot(self, slot: int) -> None:
        slots = self.cfg.slot_profiles()
        if 0 <= slot < 3 and slots[slot]:
            self.activateProfile(slots[slot])

    @Slot(str, result=str)
    def createProfile(self, name: str) -> str:
        name = name.strip()
        err = self._check_name(name)
        if err:
            return err
        clone = copy.deepcopy(self.cfg.profiles[self._edit])
        clone.name = name
        self.cfg.profiles[name] = clone
        self._edit = name
        self._commit()
        self.toast.emit(f"Created “{name}” from a copy of the current profile", False)
        return ""

    @Slot(str, result=str)
    def renameProfile(self, new: str) -> str:
        new = new.strip()
        old = self._edit
        if new == old:
            return ""
        err = self._check_name(new)
        if err:
            return err
        # keep insertion order
        self.cfg.profiles = {(new if n == old else n): p for n, p in self.cfg.profiles.items()}
        self.cfg.profiles[new].name = new
        self.cfg.m_slots = [new if s == old else s for s in self.cfg.m_slots]
        if self.cfg.default_profile == old:
            self.cfg.default_profile = new
        for p in self.cfg.profiles.values():
            for spec in p.keys.values():
                if spec.get("type") == "profile" and spec.get("name") == old:
                    spec["name"] = new
        self._edit = new
        if self._active == old:
            self._active = new
        self._commit()
        return ""

    @Slot(result=str)
    def deleteProfile(self) -> str:
        if len(self.cfg.profiles) <= 1:
            return "The last profile cannot be deleted"
        old = self._edit
        self.cfg.set_slot(old, None)
        del self.cfg.profiles[old]
        if self.cfg.default_profile == old:
            self.cfg.default_profile = next(iter(self.cfg.profiles))
        for p in self.cfg.profiles.values():
            for k in [k for k, s in p.keys.items() if s.get("type") == "profile" and s.get("name") == old]:
                del p.keys[k]
        self._edit = self.cfg.default_profile
        self._commit()
        self.toast.emit(f"Deleted “{old}”", False)
        return ""

    def _check_name(self, name: str) -> str:
        if not name:
            return "Enter a name"
        if name == "next":
            return "“next” is reserved"
        if name in self.cfg.profiles:
            return f"“{name}” already exists"
        if len(name) > 24:
            return "Use at most 24 characters"
        return ""

    # ======================================================================
    # actions: profile settings
    # ======================================================================
    @Slot(str, "QVariant")
    def setProfileValue(self, field: str, value) -> None:
        p = self.cfg.profiles[self._edit]
        delay = False
        live = self._online and self._active == self._edit
        if field == "color":
            from PySide6.QtGui import QColor
            c = QColor(value)
            if not c.isValid():
                return
            p.color = (c.red(), c.green(), c.blue())
            delay = True
            if live:
                self._send("set_color", color=list(p.color))
        elif field == "brightness":
            p.brightness = max(0, min(100, int(value)))
            delay = True
            if live:
                self._send("set_brightness", brightness=p.brightness)
        elif field == "stickMode":
            if value not in config.STICK_MODES:
                return
            p.stick.mode = value
        elif field == "deadzone":
            p.stick.deadzone = max(0, min(90, int(value)))
            delay = True
        elif field == "speed":
            p.stick.speed = round(max(0.1, min(5.0, float(value))), 2)
            delay = True
        elif field == "accel":
            p.stick.accel = round(max(1.0, min(3.0, float(value))), 2)
            delay = True
        elif field == "match":
            pats = [m.strip() for m in str(value).split(",") if m.strip()]
            import re
            for pat in pats:
                try:
                    re.compile(pat)
                except re.error as e:
                    self.toast.emit(f"Bad pattern “{pat}”: {e}", True)
                    return
            p.match = pats
            delay = True
        elif field == "slot":
            slot = int(value)
            self.cfg.set_slot(self._edit, slot if 0 <= slot < 3 else None)
        elif field == "isDefault":
            if value:
                self.cfg.default_profile = self._edit
        else:
            return
        self._commit(delay=delay)

    # ======================================================================
    # actions: bindings
    # ======================================================================
    @Slot(str, "QVariantMap", result=str)
    def setBinding(self, key: str, spec: dict) -> str:
        if key not in K.BINDABLE:
            return f"{key} cannot be bound"
        spec = _clean_spec(dict(spec))
        p = self.cfg.profiles[self._edit]
        if spec.get("type", "none") == "none":
            p.keys.pop(key, None)
            self._commit()
            return ""
        errs = config.validate_binding(spec)
        if errs:
            return "; ".join(errs)
        p.keys[key] = spec
        self._commit()
        return ""

    @Slot(str)
    def clearBinding(self, key: str) -> None:
        p = self.cfg.profiles[self._edit]
        if p.keys.pop(key, None) is not None:
            self._commit()

    @Slot(str, str)
    def copyBindingTo(self, key: str, target: str) -> None:
        p = self.cfg.profiles[self._edit]
        if key in p.keys and target in K.BINDABLE:
            p.keys[target] = copy.deepcopy(p.keys[key])
            self._commit()

    @Slot("QVariantMap", result=str)
    def validate(self, spec: dict) -> str:
        spec = _clean_spec(dict(spec))
        if spec.get("type", "none") == "none":
            return ""
        return "; ".join(config.validate_binding(spec))

    @Slot(int, int, int, result=str)
    def comboFromKey(self, scancode: int, qt_key: int, modifiers: int) -> str:
        return combo_from_key(scancode, qt_key, modifiers)

    @Slot("QVariantMap", result=str)
    def describe(self, spec: dict) -> str:
        return short_label(_clean_spec(dict(spec)))

    @Slot(str)
    def testCommand(self, cmd: str) -> None:
        if not cmd.strip():
            return
        ok = QProcess.startDetached("/bin/sh", ["-c", cmd])
        if isinstance(ok, tuple):
            ok = ok[0]
        self.toast.emit("Command started" if ok else "Could not start the command", not ok)

    # ======================================================================
    # actions: general
    # ======================================================================
    @Slot(str, "QVariant")
    def setGeneral(self, field: str, value) -> None:
        c = self.cfg
        delay = False
        if field == "lcdScreen" and value in config.SCREENS:
            c.lcd_screen = value
        elif field == "lcdInvert":
            c.lcd_invert = bool(value)
        elif field == "effect" and value in config.SCREENSAVER_EFFECTS:
            c.screensaver_effect = value
        elif field == "city" and value in config.PRAYER_CITIES:
            c.prayer_city = value
        elif field == "clock12h":
            c.clock_12h = bool(value)
        elif field == "recordSource" and value in ("g13", "all_keyboards"):
            c.record_source = value
        elif field == "notifyEnabled":
            c.notifications.enabled = bool(value)
        elif field == "notifyTimeout":
            c.notifications.timeout = max(1, min(120, int(value)))
            delay = True
        elif field == "ignoreApps":
            c.notifications.ignore_apps = [a.strip() for a in str(value).split(",") if a.strip()]
            delay = True
        else:
            return
        self._commit(delay=delay)

    @Slot(str, bool)
    def setScreenInRotation(self, screen: str, on: bool) -> None:
        if screen not in config.SCREENS:
            return
        cur = self.cfg.rotation()
        if on and screen not in cur:
            cur = cur + [screen]
        elif not on and screen in cur:
            if len(cur) == 1:
                self.toast.emit("Keep at least one screen in the rotation", True)
                self.configChanged.emit()
                return
            cur = [s for s in cur if s != screen]
        self.cfg.screens = cur
        self._commit()

    @Slot(str, int)
    def moveScreen(self, screen: str, delta: int) -> None:
        """Move a screen earlier (-1) or later (+1) in the ▲ / ▼ rotation."""
        cur = self.cfg.rotation()
        if screen not in cur:
            return
        i = cur.index(screen)
        j = max(0, min(len(cur) - 1, i + delta))
        if i == j:
            return
        cur.insert(j, cur.pop(i))
        self.cfg.screens = cur
        self._commit()

    # ======================================================================
    # actions: live LCD
    # ======================================================================
    @Slot(str)
    def showScreen(self, screen: str) -> None:
        if self._online:
            self._send("set_screen", tag="screen", screen=screen)
        else:
            if screen in config.SCREENS:
                self._local.set_screen(screen)
            self._render_local()
            self.stateChanged.emit()

    @Slot(str)
    def nav(self, ev: str) -> None:
        if self._online:
            self._send("nav", tag="screen", event=ev)
        else:
            self._local.navigate(ev)
            self._render_local()
            self.stateChanged.emit()

    @Slot(str)
    def pomodoro(self, action: str) -> None:
        if self._online:
            self._send("pomodoro", tag="user", action=action, activate=True)
        else:
            self._local.set_screen("pomodoro")
            self._local.pomodoro_action(action)
            self._render_local()
            self.stateChanged.emit()

    @Slot(bool)
    def testNotification(self, arabic: bool) -> None:
        if arabic:
            app, summary, body = "تيليجرام", "رسالة جديدة", "تم تفعيل دعم اللغة العربية على الشاشة"
        else:
            app, summary, body = "g13ctl", "Hello from g13ctl", "Desktop notifications reach the LCD."
        if self._online:
            self._send("notify", tag="user", app=app, summary=summary, body=body, urgency=1)
        else:
            self._local.push_notification(Notification(app=app, summary=summary, body=body))
            self._render_local()

    @Slot()
    def dismiss(self) -> None:
        if self._online:
            self._send("clear_notifications", tag="user")
        else:
            self._local.clear_notifications()
            self._render_local()

    @Slot()
    def toggleBacklight(self) -> None:
        if self._online:
            self._backlight = not self._backlight
            self._send("set_backlight", tag="user", on="toggle")
            self.stateChanged.emit()

    @Slot()
    def toggleRecording(self) -> None:
        if not self._online:
            self.toast.emit("Start g13ctld to record macros", True)
            return
        self._send("record", tag="user", action="cancel" if self._recording != "idle" else "start")
        self._recording = "idle" if self._recording != "idle" else "armed"
        self.stateChanged.emit()

    # ======================================================================
    # actions: service
    # ======================================================================
    @Slot()
    def startDaemon(self) -> None:
        if self._starting:
            return
        self._starting = True
        self.stateChanged.emit()
        systemctl = shutil.which("systemctl")
        if not systemctl:
            self._start_direct()
            return
        proc = QProcess(self)
        proc.finished.connect(lambda code, _status: self._systemctl_done(proc, code))
        proc.errorOccurred.connect(lambda _err: self._systemctl_done(proc, -1))
        proc.start(systemctl, ["--user", "restart", "g13ctld.service"])

    def _systemctl_done(self, proc: QProcess, code: int) -> None:
        if proc.property("handled"):
            return
        proc.setProperty("handled", True)
        proc.deleteLater()
        if code == 0:
            QTimer.singleShot(8000, self._start_timeout)
        else:
            self._start_direct()

    def _start_direct(self) -> None:
        # No user unit installed (or no systemd): run the daemon detached.
        exe = shutil.which("g13ctld")
        args = [exe] if exe else [sys.executable, "-m", "g13ctl.daemon"]
        ok = QProcess.startDetached(args[0], args[1:])
        if isinstance(ok, tuple):
            ok = ok[0]
        if not ok:
            self._starting = False
            self.stateChanged.emit()
            self.toast.emit("Could not start g13ctld — run ./install.sh", True)
        else:
            QTimer.singleShot(8000, self._start_timeout)

    def _start_timeout(self) -> None:
        if self._starting and not self._online:
            self._starting = False
            self.stateChanged.emit()
            self.toast.emit("g13ctld did not come up — see: journalctl --user -u g13ctld", True)

    @Slot()
    def reloadDaemon(self) -> None:
        self._send("reload", tag="reload", quiet=False)


def _clean_spec(spec: dict) -> dict:
    """QML hands us JS values: drop empty/irrelevant fields and coerce macro steps."""
    t = spec.get("type", "none")
    keep = {
        "key": ("keys",), "text": ("text",), "cmd": ("cmd",),
        "macro": ("steps", "repeat"), "profile": ("name",), "lcd": ("screen",),
    }.get(t, ())
    out: dict = {"type": t}
    for k in keep:
        if k in spec and spec[k] is not None:
            out[k] = spec[k]
    if t == "key" and isinstance(out.get("keys"), str):
        out["keys"] = out["keys"].strip().lower().replace(" ", "")
    if t == "cmd" and isinstance(out.get("cmd"), str):
        out["cmd"] = out["cmd"].strip()
    if t == "macro":
        steps = []
        for s in out.get("steps") or []:
            if isinstance(s, (list, tuple)) and len(s) == 2:
                op, arg = s[0], s[1]
                if op == "sleep":
                    try:
                        arg = int(float(arg))
                    except (TypeError, ValueError):
                        pass
                elif op != "text":
                    arg = str(arg).strip().lower().replace(" ", "")
                steps.append([op, arg])
        out["steps"] = steps
        out.setdefault("repeat", "once")
    return out
