"""g13ctld — main asyncio daemon."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import signal
import time
from pathlib import Path
from typing import Callable

from . import actions, config, device, hyprland, ipc, keys as K, media, notifications, recorder, stats, stick
from .lcd.canvas import HEIGHT, WIDTH, Canvas
from .lcd.device import LCD
from .lcd.nav import StickNav
from .lcd.pomodoro import pomodoro_from_dict, pomodoro_to_dict
from .lcd.screens import ProfileInfo, ScreenManager
from .leds import LEDs
from .output import FakeOutput, Output, UInputOutput

log = logging.getLogger("g13ctld")

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03
SYN_REPORT = 0
SYN_DROPPED = 3


def _flag(v) -> bool:
    """IPC boolean: accept JSON bools/numbers and the usual strings ("off" is False)."""
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "off", "no")
    return bool(v)


def _state_path(config_path: Path) -> Path:
    """Where runtime state (the Pomodoro timer) is kept between daemon runs.

    The real config keeps it under $XDG_STATE_HOME; any other config (tests, a
    second instance) keeps it beside that config so it never touches the user's."""
    if Path(config_path) == Path(config.CONFIG_PATH):
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        return base / "g13ctl" / "state.json"
    return Path(config_path).with_name(Path(config_path).stem + ".state.json")


class Daemon:
    def __init__(self, config_path: Path = config.CONFIG_PATH, dry_run: bool = False):
        self.config_path = config_path
        self.dry_run = dry_run
        self.config_error: str | None = None
        try:
            self.cfg = config.load(config_path)
        except (config.ConfigError, OSError) as e:
            # keep running on built-in defaults so the G13 still works; the broken
            # file is left untouched (see _persist) until fixed + reloaded
            log.error("cannot load %s: %s -- using built-in defaults until it is fixed", config_path, e)
            self.config_error = str(e)
            self.cfg = config.default_config()
            self.cfg.warnings.append(f"config not loaded, using defaults: {e}")
        self.out: Output = FakeOutput() if dry_run else self._open_output()
        self._evdev_missing_logged = False
        self._last_hw_error: str | None = None
        self._last_output_retry = 0.0
        self._down: set[str] = set()  # physical G13 keys currently held

        # hardware handles (populated when a G13 is connected)
        self.paths: device.G13Paths | None = None
        self.leds = LEDs({})
        self.lcd: LCD | None = None
        self._hw_tasks: list[asyncio.Task] = []
        self._devs: list = []

        # profile & action state
        self.manual_profile = self.cfg.default_profile
        self.active_profile = self.cfg.default_profile
        self.auto_switched = False
        self.actions: dict[str, actions.Action] = {}
        self.pressed_actions: dict[str, actions.Action] = {}

        # subsystems
        self.stick = stick.Stick(self.out, self.profile.stick)
        self.stats_collector = stats.Stats()
        self.screens = ScreenManager(
            screen=self.cfg.lcd_screen,
            notif_timeout=float(self.cfg.notifications.timeout),
            clock_12h=self.cfg.clock_12h,
            screensaver_effect=self.cfg.screensaver_effect,
            prayer_city=self.cfg.prayer_city,
            rotation=self.cfg.rotation(),
        )
        self.nav = StickNav()
        self.state_path = _state_path(config_path)
        self._saved_pomodoro: dict | None = None
        self._load_pomodoro()
        self.last_canvas: Canvas = Canvas()
        self.custom_canvas: tuple[Canvas, float] | None = None  # (canvas, expires_monotonic)
        self._force_media_poll: bool = False
        self._published_screen: str | None = None
        self._published_bits: bytes | None = None

        self.recorder = recorder.Recorder(
            set_led=self._rec_led,
            set_overlay=self._rec_overlay,
            save=self._rec_save,
            source=self.cfg.record_source,
        )
        self.out.listeners.append(self.recorder.on_output)

        self.ipc = ipc.IPCServer(self._handle_ipc)
        self._apply_profile(self.active_profile, toast=False)

    def _open_output(self, quiet: bool = False) -> Output:
        try:
            out = UInputOutput()
            self.output_problem = ""
            return out
        except ImportError:
            self.output_problem = "no_evdev"
            if not quiet:
                log.error("python-evdev is not installed: G13 keys cannot be sent to the desktop "
                          "(install python-evdev / python3-evdev)")
            return FakeOutput()
        except Exception as e:
            self.output_problem = "uinput_denied" if isinstance(e, PermissionError) else f"uinput: {e}"
            if not quiet:
                log.warning("cannot open /dev/uinput (%s); key output disabled, will keep retrying", e)
            return FakeOutput()

    def _retry_output(self) -> None:
        """uinput may become usable after start (module loaded / seat ACL applied
        late at login): swap the dry-run sink for the real one when it does."""
        if self.dry_run or isinstance(self.out, UInputOutput):
            return
        now = time.monotonic()
        if now - self._last_output_retry < 10.0:
            return
        self._last_output_retry = now
        new = self._open_output(quiet=True)
        if isinstance(new, FakeOutput):
            return
        old = self.out
        old.release_all()
        new.listeners = old.listeners
        self.out = new
        self.stick.out = new
        log.info("virtual keyboard/mouse (uinput) opened")

    @property
    def profile(self) -> config.Profile:
        return self.cfg.profiles[self.active_profile]

    # -- profile management -------------------------------------------------
    def _apply_profile(self, name: str, toast: bool = True) -> None:
        if name not in self.cfg.profiles:
            return
        # G-keys physically held keep their old action until released, so the
        # release reaches the action that pressed (no stuck / prematurely released
        # keys when a focus change or M-key switches profile mid-hold). Background
        # work nobody can stop any more is cancelled: toggle macros, and while_held
        # macros whose key is no longer held. Finite text / once-macros finish, so
        # a macro that itself triggers an auto-switch isn't cut off half way.
        held = {id(a) for a in self.pressed_actions.values()}
        for act in self.actions.values():
            if isinstance(act, actions.MacroAction):
                if act.repeat == "toggle" or (act.repeat == "while_held" and id(act) not in held):
                    act.stop()

        self.active_profile = name
        prof = self.profile
        self.actions = {k: actions.build(spec) for k, spec in prof.keys.items()}
        self.stick.stop()
        self.stick.reconfigure(prof.stick)
        self.nav.reset()

        slots = self.cfg.slot_profiles()
        slot = self.cfg.slot_of(name)
        self.leds.brightness = prof.brightness
        self.leds.set_color(prof.color)
        self.leds.set_m(slot)

        self.screens.profile = ProfileInfo(
            name=name,
            slot=slot,
            slots=slots,
            stick_mode=prof.stick.mode,
            auto=self.auto_switched,
        )
        if toast:
            tag = f"M{slot + 1}: {name}" if slot is not None else name
            self.screens.show_toast("Profile", tag, seconds=1.2)
            self._flush_lcd()
        self.ipc.publish({"event": "profile", "profile": name, "auto": self.auto_switched, "slot": slot})

    def switch_profile(self, name: str, manual: bool = True) -> None:
        if name == "next":
            names = list(self.cfg.profiles)
            idx = (names.index(self.active_profile) + 1) % len(names)
            name = names[idx]
        if name not in self.cfg.profiles:
            log.warning("unknown profile %r", name)
            return
        if manual:
            self.manual_profile = name
            self.auto_switched = False
        self._apply_profile(name, toast=True)

    def lcd_command(self, screen: str) -> None:
        self.custom_canvas = None
        self.screens.set_screen(screen)
        self._flush_lcd()

    def lcd_nav(self, ev: str) -> None:
        """Stick navigation on the LCD (only reached in stick mode "lcd")."""
        self.custom_canvas = None
        effect = self.screens.navigate(ev)
        if effect and effect[0] == "media":
            self._after_media_action(effect[1], effect[2])
        elif effect and effect[0] == "profile":
            self.switch_profile(effect[1], manual=True)
        self._flush_lcd()

    def reload_config(self, quiet: bool = False) -> list[str]:
        try:
            self.cfg = config.load(self.config_path)
        except (config.ConfigError, OSError) as e:
            log.error("config reload failed: %s", e)
            if not quiet:
                self.screens.show_toast("Config error", str(e), seconds=3.0)
                self._flush_lcd()
            return [str(e)]
        self.screens.notif_timeout = float(self.cfg.notifications.timeout)
        self.screens.clock_12h = self.cfg.clock_12h
        self.screens.screensaver_effect = self.cfg.screensaver_effect
        self.screens.rotation = self.cfg.rotation()
        self.screens.prayers.set_city(self.cfg.prayer_city)
        self.recorder.source = self.cfg.record_source
        self.config_error = None
        if self.manual_profile not in self.cfg.profiles:
            self.manual_profile = self.cfg.default_profile
        target = self.active_profile if self.active_profile in self.cfg.profiles else self.manual_profile
        self._apply_profile(target, toast=False)
        if not quiet:
            self.screens.show_toast("g13ctl", "Config reloaded", seconds=1.0)
        self._flush_lcd(force=True)
        return list(self.cfg.warnings)

    # -- runtime state (survives restarts) -----------------------------------
    def _load_pomodoro(self) -> None:
        try:
            data = json.loads(self.state_path.read_text())
            self.screens.pomodoro = pomodoro_from_dict(data.get("pomodoro", {}), time.monotonic(), time.time())
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, AttributeError) as e:
            log.warning("ignoring unreadable state file %s: %s", self.state_path, e)

    def _save_pomodoro(self, force: bool = False) -> None:
        """Write the Pomodoro timer when anything about it changed (a running
        countdown is stored as its end time, so ticking alone writes nothing)."""
        snap = pomodoro_to_dict(self.screens.pomodoro, time.monotonic(), time.time())
        key = dict(snap)
        if key.get("running"):
            key.pop("remaining_s", None)
            key["ends_at"] = round(key.get("ends_at", 0.0))
        if not force and key == self._saved_pomodoro:
            return
        self._saved_pomodoro = key
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_name(self.state_path.name + ".tmp")
            tmp.write_text(json.dumps({"pomodoro": snap}))
            os.replace(tmp, self.state_path)
        except OSError as e:
            log.debug("cannot save state to %s: %s", self.state_path, e)

    # -- saving ---------------------------------------------------------------
    def _persist(self, mutate: Callable[[config.Config], None]) -> None:
        """Apply ``mutate`` to the in-memory config and to the config file.

        The change is applied to a fresh copy of the file rather than dumping the
        daemon's (possibly stale) config: edits made by the GUI / an editor since
        the last reload are kept instead of silently overwritten. A file that
        does not parse is never replaced."""
        mutate(self.cfg)
        try:
            disk = config.load(self.config_path)
        except (config.ConfigError, OSError) as e:
            raise config.ConfigError(f"not saving: {self.config_path} has errors ({e})") from None
        mutate(disk)
        config.save(disk, self.config_path)

    # -- macro recorder callbacks -------------------------------------------
    def _rec_led(self, on: bool) -> None:
        self.leds.set_mr(on)

    def _rec_overlay(self, box: tuple[str, str] | None) -> None:
        self.screens.recording = box
        self._flush_lcd()

    def _rec_save(self, key: str, steps: list) -> None:
        if not steps:
            self.screens.show_toast("Macro empty", f"{key} unchanged", seconds=1.5)
            self._flush_lcd()
            return
        spec = {"type": "macro", "steps": steps, "repeat": "once"}
        prof_name = self.active_profile
        old = self.actions.get(key)
        if old is not None and old is not self.pressed_actions.get(key):
            old.stop()  # a running toggle macro would otherwise be unreachable forever
        self.actions[key] = actions.build(spec)

        def mutate(c: config.Config) -> None:
            if prof_name in c.profiles:
                c.profiles[prof_name].keys[key] = dict(spec)
        try:
            self._persist(mutate)
            self.screens.show_toast("Macro saved", f"{key}: {len(steps)} steps", seconds=1.8)
        except Exception as e:
            log.error("saving macro failed: %s", e)
            self.screens.show_toast("Save failed", str(e), seconds=2.5)
        self._flush_lcd()
        self.ipc.publish({"event": "macro_saved", "profile": self.active_profile, "key": key, "steps": steps})

    # -- input handling -----------------------------------------------------
    async def on_key_event(self, code: int, value: int) -> None:
        if value not in (0, 1):  # ignore kernel key-repeat (2)
            return
        name = K.G13_CODE_TO_NAME.get(code)
        if not name:
            return
        # de-duplicate: the same key seen twice (several G13 nodes, resync after
        # SYN_DROPPED) must not press twice or release something never pressed
        if value == 1:
            if name in self._down:
                return
            self._down.add(name)
        else:
            if name not in self._down:
                return
            self._down.discard(name)
        self.ipc.publish({"event": "key", "key": name, "pressed": bool(value)})

        if value == 0 and name in self.pressed_actions:
            # release first, whatever changed since the press (profile / stick mode
            # switch, recorder state): only the action that saw the press gets it
            await self.pressed_actions.pop(name).release(self)
            return

        if self.recorder.on_g13_key(name, value):
            return

        if name == "LIGHT":
            if value == 1:
                on = self.leds.toggle_backlight()
                self.screens.show_toast("Backlight", "ON" if on else "OFF", seconds=0.8)
                self._flush_lcd()
            return

        if name in K.M_KEYS:
            if value == 1:
                idx = K.M_KEYS.index(name)
                slots = self.cfg.slot_profiles()
                if idx < len(slots) and slots[idx]:
                    self.switch_profile(slots[idx], manual=True)
            return

        # In "lcd" stick mode, clicking the stick is the LCD's select button.
        if name == "STICK_PRESS" and self.profile.stick.mode == "lcd":
            if value == 1:
                self.lcd_nav("click")
            return

        if value == 1:
            act = self.actions.get(name)
            if act:
                self.pressed_actions[name] = act
                await act.press(self)
        # releases were handled above; a release without a recorded press (the
        # press was swallowed by the recorder / LCD click) has nothing to undo

    def on_abs_event(self, code: int, value: int) -> None:
        if code not in (0, 1):
            return
        self.stick.on_abs(code, value)  # emits mouse/keys unless the mode is "lcd" / "none"
        if self.profile.stick.mode == "lcd":
            ev = self.nav.update(self.stick.x, self.stick.y, time.monotonic())
            if ev:
                self.lcd_nav(ev)
        self.ipc.publish({"event": "stick", "x": round(self.stick.x, 3), "y": round(self.stick.y, 3)})

    def media_command(self, act: str) -> dict[str, object]:
        res = self.screens.media_action(act)
        self._after_media_action(str(res.get("executed", "")), bool(res.get("handled")))
        return res

    def _after_media_action(self, executed: str, handled: bool) -> None:
        if executed not in ("toggle", "play_pause", "play", "pause", "next", "prev", "vol_up", "vol_down"):
            return
        self._force_media_poll = True
        if not handled:
            # no MPRIS player / mixer reachable: fall back to a plain media key
            key = {"toggle": "playpause", "play_pause": "playpause", "play": "playpause", "pause": "playpause",
                   "next": "nextsong", "prev": "previoussong",
                   "vol_up": "volumeup", "vol_down": "volumedown"}[executed]
            self.out.tap(K.key_code(key))

    # -- notifications & hyprland -------------------------------------------
    def on_notification(self, n: notifications.Notification) -> None:
        if not self.cfg.notifications.enabled:
            return
        if n.app.startswith("g13ctl"):
            return  # our own notify-send (Pomodoro / prayer alerts) is already on the LCD
        if n.app in self.cfg.notifications.ignore_apps:
            return
        self.screens.push_notification(n)
        self._flush_lcd()
        self.ipc.publish({
            "event": "notification",
            "app": n.app,
            "summary": n.summary,
            "body": n.body,
            "urgency": n.urgency,
            "progress": n.progress,
        })

    def on_window_focus(self, cls: str, title: str) -> None:
        if self.recorder.state != recorder.Recorder.IDLE:
            return
        patterns = {name: p.match for name, p in self.cfg.profiles.items() if p.match}
        matched = hyprland.match_profile(patterns, cls, title)
        if matched:
            if matched != self.active_profile or not self.auto_switched:
                self.auto_switched = True
                self._apply_profile(matched, toast=True)
        elif self.auto_switched:
            self.auto_switched = False
            self._apply_profile(self.manual_profile, toast=True)

    # -- hardware lifecycle -------------------------------------------------
    def _release_everything(self) -> None:
        """Stop all running actions and release every emitted key/button. Used
        when the G13 goes away (its key releases will never arrive) and on exit."""
        for act in list(self.actions.values()) + list(self.pressed_actions.values()):
            try:
                act.stop()
            except Exception:
                log.exception("stopping action failed")
        self.pressed_actions.clear()
        self._down.clear()
        self.stick.center()
        self.nav.reset()
        self.out.release_all()

    def _hw_problem(self, msg: str) -> None:
        """Log a hardware problem once per distinct message (the hotplug loop
        retries every 2 s; don't flood the journal)."""
        if msg != self._last_hw_error:
            log.warning("%s; will keep retrying", msg)
            self._last_hw_error = msg

    def _connect_hardware(self, paths: device.G13Paths) -> bool:
        try:
            import evdev
        except ImportError:
            evdev = None
            if not self._evdev_missing_logged:
                log.error("python-evdev is not installed: G13 keys and stick are disabled "
                          "(LCD and LEDs still work). Install python-evdev / python3-evdev.")
                self._evdev_missing_logged = True

        nodes = list(paths.events) or [n for n in (paths.keys_event, paths.stick_event) if n]
        devs = []
        lcd = None
        try:
            if evdev is not None:
                for node in nodes:
                    d = evdev.InputDevice(node)
                    devs.append(d)
                    d.grab()
            lcd = LCD(paths.hidraw) if paths.hidraw else None
        except OSError as e:
            self._hw_problem(f"could not open G13 ({e})")
            for d in devs:
                try:
                    d.close()
                except OSError:
                    pass
            return False
        self._last_hw_error = None

        self.paths = paths
        self._devs = devs
        self.lcd = lcd
        self.leds = LEDs(paths.leds, paths.hidraw)
        for d in devs:
            try:
                caps = d.capabilities()
                if EV_ABS in caps:
                    ax = d.absinfo(0)
                    ay = d.absinfo(1)
                    self.stick.set_ranges(ax.min, ax.max, ay.min, ay.max)
                    break
            except (OSError, AttributeError, KeyError):
                pass
        self._down.clear()
        self.stick.center()
        self._apply_profile(self.active_profile, toast=False)
        self.screens.show_toast("g13ctl", f"Ready ({self.active_profile})", seconds=1.5)
        self._flush_lcd(force=True)

        loop = asyncio.get_running_loop()
        self._hw_tasks = [loop.create_task(self._read_dev(d)) for d in devs]
        log.info("G13 connected: inputs=%s lcd=%s", ",".join(nodes) if devs else "none", paths.hidraw)
        self.ipc.publish({"event": "device", "connected": True})
        return True

    def _disconnect_hardware(self) -> None:
        if self.paths is None and not self._devs and self.lcd is None:
            return  # already disconnected (several readers may fail at once)
        for t in self._hw_tasks:
            if t is not asyncio.current_task():
                t.cancel()
        self._hw_tasks = []
        for d in self._devs:
            try:
                d.ungrab()
            except OSError:
                pass
            try:
                d.close()
            except OSError:
                pass
        self._devs = []
        if self.lcd:
            self.lcd.close()
            self.lcd = None
        self.leds = LEDs({})
        self.paths = None
        self._release_everything()
        log.info("G13 disconnected")
        self.ipc.publish({"event": "device", "connected": False})

    async def _read_dev(self, dev) -> None:
        """Read one G13 evdev node: keys and stick axes may arrive on any node."""
        dropping = False
        try:
            async for ev in dev.async_read_loop():
                try:
                    if ev.type == EV_SYN:
                        if ev.code == SYN_DROPPED:
                            dropping = True  # kernel buffer overflowed: events were lost
                        elif ev.code == SYN_REPORT and dropping:
                            dropping = False
                            await self._resync_keys(dev)
                    elif dropping:
                        continue  # partial packet after a drop; resync instead
                    elif ev.type == EV_KEY:
                        await self.on_key_event(ev.code, ev.value)
                    elif ev.type == EV_ABS:
                        self.on_abs_event(ev.code, ev.value)
                except Exception:
                    log.exception("error handling G13 event")
        except OSError:
            self._disconnect_hardware()

    async def _resync_keys(self, dev) -> None:
        """After SYN_DROPPED, release keys whose release event was lost (they would
        otherwise stay stuck down). Lost presses are not replayed: firing a command
        or macro late would be worse than missing it."""
        try:
            active = set(dev.active_keys())
            mine = set(dev.capabilities().get(EV_KEY, []))
        except OSError:
            return
        for code in mine:
            name = K.G13_CODE_TO_NAME.get(code)
            if not name:
                continue
            if name in self._down and code not in active:
                await self.on_key_event(code, 0)

    async def _hotplug_loop(self) -> None:
        seen: str | None = None
        while True:
            try:
                self._retry_output()
                if self.paths is None:
                    p = device.find_g13()
                    if p and p.hid_sysfs != seen:
                        # just appeared: give the kernel a moment to create every
                        # input node and udev to apply permissions, then rescan
                        seen = p.hid_sysfs
                        await asyncio.sleep(1.0)
                        p = device.find_g13()
                    if p:
                        self._connect_hardware(p)
                    else:
                        seen = None
                elif not Path(self.paths.hid_sysfs).exists():
                    self._disconnect_hardware()
                    seen = None
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("hotplug check failed")
            await asyncio.sleep(2.0)

    # -- LCD loop -----------------------------------------------------------
    def _flush_lcd(self, force: bool = False) -> None:
        now = time.monotonic()
        if self.custom_canvas and now < self.custom_canvas[1]:
            c = self.custom_canvas[0]
            if self.cfg.lcd_invert:  # pushed frames follow the LCD polarity setting too
                src = c
                c = Canvas(src.w, src.h)
                c.blit(src)
                c.invert(0, 0, src.w, src.h)
        else:
            self.custom_canvas = None
            c = self.screens.render(now=now)
            if self.cfg.lcd_invert:
                c.invert(0, 0, WIDTH, HEIGHT)
        self.last_canvas = c
        if self.screens.screen != self._published_screen:
            self._published_screen = self.screens.screen
            self.ipc.publish({"event": "screen", "screen": self.screens.screen})
        changed = True
        if self.lcd:
            try:
                changed = self.lcd.show(c, force=force)
            except OSError:
                self._disconnect_hardware()
        if changed and self.ipc.has_subscribers:
            bits = c.to_bits()
            if force or bits != self._published_bits:  # no LCD: publish changes only
                self._published_bits = bits
                self.ipc.publish({"event": "lcd", "bits": base64.b64encode(bits).decode()})

    async def _poll_media(self) -> None:
        try:
            self.screens.media = await media.now_playing()
        except Exception:
            log.debug("media poll failed", exc_info=True)

    async def _lcd_loop(self) -> None:
        last_stats = 0.0
        last_media = 0.0
        media_task: asyncio.Task | None = None
        try:
            while True:
                now = time.monotonic()
                try:
                    if self.profile.stick.mode == "lcd":
                        ev = self.nav.update(self.stick.x, self.stick.y, now)  # hold-to-repeat
                        if ev:
                            self.lcd_nav(ev)
                    self.screens.tick(now)
                    self._save_pomodoro()
                    if now - last_stats >= 1.0:
                        last_stats = now
                        # off the event loop: nvidia-smi can take hundreds of ms and
                        # would stall G13 key handling
                        self.screens.stats = await asyncio.get_running_loop().run_in_executor(
                            None, self.stats_collector.sample)
                        self.screens.prayers.check_adhan_trigger(
                            on_adhan=lambda title, body: self.screens.push_notification(
                                notifications.Notification(app="Prayers", summary=title, body=body)
                            )
                        )
                    if self.screens.screen == "media" and (
                        now - last_media >= 2.0 or (self._force_media_poll and now - last_media >= 0.35)
                    ) and (media_task is None or media_task.done()):
                        # polled in the background: a hung MPRIS player (busctl waits
                        # up to 2 s per property) must not freeze the LCD and stick nav
                        media_task = asyncio.get_running_loop().create_task(self._poll_media())
                        last_media = now
                        self._force_media_poll = False
                    self._flush_lcd()
                except Exception:
                    log.exception("LCD loop error")  # never let one bad frame kill the LCD
                await asyncio.sleep(0.05 if self.screens.needs_fast_refresh else 0.25)
        finally:
            if media_task is not None:
                media_task.cancel()

    # -- IPC ----------------------------------------------------------------
    async def _handle_ipc(self, req: dict) -> dict:
        cmd = req.get("cmd")
        if cmd == "status":
            return {
                "ok": True,
                "connected": self.paths is not None,
                "device": {
                    "keys": self.paths.keys_event,
                    "stick": self.paths.stick_event,
                    "hidraw": self.paths.hidraw,
                } if self.paths else None,
                "profile": self.active_profile,
                "manual_profile": self.manual_profile,
                "auto_switched": self.auto_switched,
                "profiles": list(self.cfg.profiles),
                "m_slots": self.cfg.slot_profiles(),
                "screen": self.screens.screen,
                "screens": self.screens.rotation,
                "screensaver_effect": self.screens.screensaver_effect,
                "prayer_city": self.screens.prayers.city,
                "clock_12h": self.screens.clock_12h,
                "backlight": self.leds.backlight_on,
                "brightness": self.leds.brightness,
                "lcd_invert": self.cfg.lcd_invert,
                "color": list(self.profile.color),
                "stick_mode": self.profile.stick.mode,
                "recording": self.recorder.state,
                "warnings": self.cfg.warnings,
                "config_error": self.config_error,
                "uinput": isinstance(self.out, UInputOutput),
                # why key output is off: "" | "dry_run" | "no_evdev" | "uinput_denied" | "uinput: <error>"
                "output_problem": "dry_run" if self.dry_run else getattr(self, "output_problem", ""),
            }
        if cmd == "reload":
            warnings = self.reload_config(quiet=bool(req.get("quiet")))
            return {"ok": True, "warnings": warnings, "profile": self.active_profile}
        if cmd == "set_profile":
            name = str(req.get("name", ""))
            if name != "next" and name not in self.cfg.profiles:
                return {"ok": False, "error": f"unknown profile {name!r}"}
            self.switch_profile(name, manual=True)
            return {"ok": True, "profile": self.active_profile}
        if cmd == "set_screen":
            scr = str(req.get("screen", ""))
            if scr not in config.LCD_TARGETS:
                return {"ok": False, "error": f"screen must be one of {', '.join(config.LCD_TARGETS)}"}
            self.lcd_command(scr)
            return {"ok": True, "screen": self.screens.screen}
        if cmd == "nav":
            ev = str(req.get("event", ""))
            if ev not in ("up", "down", "left", "right", "click"):
                return {"ok": False, "error": "event must be up, down, left, right or click"}
            self.lcd_nav(ev)
            return {"ok": True, "screen": self.screens.screen}
        if cmd == "set_color":
            rgb = req.get("color", [255, 255, 255])
            if not isinstance(rgb, list) or len(rgb) != 3:
                return {"ok": False, "error": "color must be [r, g, b]"}
            c = (int(rgb[0]) & 255, int(rgb[1]) & 255, int(rgb[2]) & 255)
            self.leds.set_color(c)
            if req.get("save"):
                prof = self.active_profile

                def mutate(cfg: config.Config) -> None:
                    if prof in cfg.profiles:
                        cfg.profiles[prof].color = c
                self._persist(mutate)
            return {"ok": True, "color": list(c)}
        if cmd == "set_backlight":
            mode = req.get("on", "toggle")
            if mode == "toggle":
                on = self.leds.toggle_backlight()
            else:
                on = _flag(mode)
                self.leds.set_backlight(on)
            return {"ok": True, "backlight": on}
        if cmd == "set_brightness":
            pct = max(0, min(100, int(req.get("brightness", 100))))
            self.leds.set_brightness(pct)
            if req.get("save"):
                prof = self.active_profile

                def mutate(cfg: config.Config) -> None:
                    if prof in cfg.profiles:
                        cfg.profiles[prof].brightness = pct
                self._persist(mutate)
            return {"ok": True, "brightness": pct}
        if cmd == "set_lcd_invert":
            mode = req.get("invert", "toggle")
            inv = (not self.cfg.lcd_invert) if mode == "toggle" else _flag(mode)
            self.cfg.lcd_invert = inv
            if req.get("save"):
                self._persist(lambda cfg: setattr(cfg, "lcd_invert", inv))
            self._flush_lcd(force=True)
            return {"ok": True, "lcd_invert": inv}
        if cmd == "set_clock_12h":
            mode = req.get("clock_12h", "toggle")
            val = (not self.screens.clock_12h) if mode == "toggle" else _flag(mode)
            self.screens.clock_12h = val
            self.cfg.clock_12h = val
            if req.get("save"):
                self._persist(lambda cfg: setattr(cfg, "clock_12h", val))
            self._flush_lcd(force=True)
            return {"ok": True, "clock_12h": val}
        if cmd == "set_screensaver_effect":
            eff = str(req.get("effect", "auto"))
            if eff not in config.SCREENSAVER_EFFECTS:
                return {"ok": False, "error": f"effect must be one of {', '.join(config.SCREENSAVER_EFFECTS)}"}
            self.screens.screensaver_effect = eff
            self.cfg.screensaver_effect = eff
            if req.get("activate", True):
                self.screens.set_screen("screensaver")
            if req.get("save"):
                self._persist(lambda cfg: setattr(cfg, "screensaver_effect", eff))
            self._flush_lcd(force=True)
            return {"ok": True, "effect": eff, "screen": self.screens.screen}
        if cmd == "lcd_toast":
            title = str(req.get("title", "g13ctl"))
            line = str(req.get("line", ""))
            sec = float(req.get("seconds", 3.0))
            self.screens.show_toast(title, line, seconds=sec)
            self._flush_lcd()
            return {"ok": True}
        if cmd == "notify":
            n = notifications.Notification(
                app=str(req.get("app", "g13ctl")),
                summary=str(req.get("summary", "")),
                body=str(req.get("body", "")),
                urgency=int(req.get("urgency", 1)),
                progress=int(req["progress"]) if req.get("progress") is not None else None,
            )
            self.screens.push_notification(n)
            self._flush_lcd(force=True)
            return {"ok": True, "queued": len(self.screens.notifications)}
        if cmd == "clear_notifications":
            self.screens.clear_notifications()
            self._flush_lcd(force=True)
            return {"ok": True}
        if cmd == "pomodoro":
            act = str(req.get("action", "status"))
            if req.get("activate", True):
                self.screens.set_screen("pomodoro")
            if act != "status":
                self.screens.pomodoro_action(act)
            self._flush_lcd(force=True)
            p = self.screens.pomodoro
            return {
                "ok": True,
                "phase": p.phase,
                "label": p.phase_label(),
                "running": p.running,
                "remaining_s": round(p.remaining_s, 1),
                "total_s": round(p.total_s, 1),
                "session_idx": p.session_idx,
                "total_completed": p.total_completed,
                "selected_idx": p.selected_idx,
                "target_mins": p.current_target_mins(),
            }
        if cmd == "prayers":
            act = str(req.get("action", "status"))
            city = req.get("city")
            if city:
                self.screens.prayers.set_city(str(city))
                self.cfg.prayer_city = self.screens.prayers.city
            if req.get("activate", True):
                self.screens.set_screen("prayers")
            if act != "status":
                self.screens.prayer_action(act)
                self.cfg.prayer_city = self.screens.prayers.city
            if req.get("save"):
                city_now = self.screens.prayers.city
                self._persist(lambda cfg: setattr(cfg, "prayer_city", city_now))
            self._flush_lcd(force=True)
            snap = self.screens.prayers.schedule_snapshot(clock_12h=self.screens.clock_12h)
            return {
                "ok": True,
                "city": snap["city"],
                "method": snap["method"],
                "next_name": snap["next_name"],
                "next_ar": snap["next_ar"],
                "next_time_12h": snap["next_time_12h"],
                "next_time_24h": snap["next_time_24h"],
                "remaining_s": snap["remaining_s"],
            }
        if cmd == "media":
            act = str(req.get("action", "status"))
            if req.get("activate", True):
                self.screens.set_screen("media")
            self.screens.media = await media.now_playing()
            if act != "status":
                self.media_command(act)
            self._flush_lcd(force=True)
            res = self.screens.media_action("status")
            res["ok"] = True
            return res
        if cmd == "lcd_frame":
            if "bits" in req:
                raw = base64.b64decode(req["bits"])
                c = Canvas.from_bits(raw, WIDTH, HEIGHT)
                dur = float(req.get("seconds", 5.0))
                self.custom_canvas = (c, time.monotonic() + dur)
                self._flush_lcd(force=True)
            return {
                "ok": True,
                "bits": base64.b64encode(self.last_canvas.to_bits()).decode(),
                "width": WIDTH,
                "height": HEIGHT,
            }
        if cmd == "record":
            action = req.get("action", "start")
            if action == "start":
                self.recorder.begin()
            elif action == "cancel":
                self.recorder.cancel()
            elif action == "stop":
                self.recorder.finish()
            return {"ok": True, "state": self.recorder.state}
        return {"ok": False, "error": f"unknown command {cmd!r}"}

    # -- lifecycle ----------------------------------------------------------
    def _on_sighup(self) -> None:
        try:
            self.reload_config()
        except Exception:
            log.exception("reload on SIGHUP failed")

    def _park_hardware(self) -> None:
        """Leave the G13 in a sane state on exit: M/MR LEDs off and a static
        'stopped' screen instead of a frozen frame (e.g. a half-drawn toast)."""
        try:
            self.leds.set_m(None)
            self.leds.set_mr(False)
        except Exception:
            log.debug("LED reset on exit failed", exc_info=True)
        if self.lcd:
            try:
                c = Canvas()
                c.text_center(17, "g13ctld stopped")
                if self.cfg.lcd_invert:
                    c.invert(0, 0, WIDTH, HEIGHT)
                self.lcd.show(c, force=True)
            except Exception:
                log.debug("LCD reset on exit failed", exc_info=True)

    async def run(self) -> None:
        await self.ipc.start()
        loop = asyncio.get_running_loop()
        stop = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        loop.add_signal_handler(signal.SIGHUP, self._on_sighup)

        notif_watcher = notifications.NotificationWatcher(self.on_notification)
        hypr_watcher = hyprland.HyprlandWatcher(self.on_window_focus)
        bg = [
            loop.create_task(self._hotplug_loop()),
            loop.create_task(self._lcd_loop()),
            loop.create_task(notif_watcher.run()),
            loop.create_task(hypr_watcher.run()),
        ]
        log.info("g13ctld started (profile=%s)", self.active_profile)
        try:
            await stop.wait()
        finally:
            log.info("g13ctld stopping")
            for t in bg:
                t.cancel()
            # let them unwind (busctl monitor terminated, LCD loop out of a frame)
            await asyncio.wait(bg, timeout=3.0)
            # every step guarded: one failure must not skip releasing held keys
            for step in (self._save_pomodoro, self.recorder.cancel, self._release_everything, self._park_hardware,
                         self._disconnect_hardware, self.out.close):
                try:
                    step()
                except Exception:
                    log.exception("shutdown step %s failed", getattr(step, "__name__", step))
            await self.ipc.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="g13ctld", description="Logitech G13 control daemon")
    p.add_argument("-c", "--config", type=Path, default=config.CONFIG_PATH, help="path to config.toml")
    p.add_argument("--dry-run", action="store_true", help="do not open /dev/uinput")
    p.add_argument("-v", "--verbose", action="store_true", help="enable debug logging")
    args = p.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    d = Daemon(config_path=args.config, dry_run=args.dry_run)
    try:
        asyncio.run(d.run())
    except ipc.SocketInUse as e:
        log.error("%s", e)
        d.out.close()
        return 1
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
