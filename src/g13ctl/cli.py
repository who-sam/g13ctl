"""g13ctl — command-line interface."""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

from . import config, device, ipc
from .lcd.canvas import HEIGHT, WIDTH, Canvas


def _req(cmd: str, **kwargs) -> dict:
    try:
        res = ipc.request(cmd, **kwargs)
    except ipc.DaemonNotRunning as e:
        print(f"error: {e}", file=sys.stderr)
        print("hint: start the daemon with 'systemctl --user start g13ctld' or 'g13ctld'", file=sys.stderr)
        raise SystemExit(1) from None
    if not res.get("ok"):
        print(f"error: {res.get('error', 'unknown error')}", file=sys.stderr)
        raise SystemExit(1)
    return res


def cmd_status(args: argparse.Namespace) -> int:
    res = _req("status")
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    conn = "connected" if res["connected"] else "disconnected"
    print(f"Device:     {conn}")
    if res.get("device"):
        d = res["device"]
        print(f"  keys:     {d['keys']}")
        print(f"  stick:    {d['stick']}")
        print(f"  lcd:      {d['hidraw']}")
    auto = " (auto-switched)" if res.get("auto_switched") else ""
    print(f"Profile:    {res['profile']}{auto}")
    print(f"Profiles:   {', '.join(res['profiles'])}")
    print(f"M1..M3:     {', '.join(s or '-' for s in res['m_slots'])}")
    print(f"Stick:      {config.STICK_MODE_LABELS.get(res['stick_mode'], res['stick_mode'])}")
    r, g, b = res["color"]
    bl = "on" if res["backlight"] else "off"
    br = res.get("brightness", 100)
    inv = "inverted (bright bg)" if res.get("lcd_invert") else "normal (dark bg)"
    clk = "12h (AM/PM)" if res.get("clock_12h", True) else "24h"
    print(f"Backlight:  {bl} ({br}%) — rgb({r}, {g}, {b}) (#{r:02x}{g:02x}{b:02x})")
    print(f"LCD screen: {res['screen']} — {inv}, clock {clk}")
    if res.get("warnings"):
        print("Warnings:")
        for w in res["warnings"]:
            print(f"  - {w}")
    return 0


def cmd_profile(args: argparse.Namespace) -> int:
    if not args.name:
        res = _req("status")
        for name in res["profiles"]:
            mark = "*" if name == res["profile"] else " "
            print(f"{mark} {name}")
        return 0
    res = _req("set_profile", name=args.name)
    print(res["profile"])
    return 0


def cmd_reload(_args: argparse.Namespace) -> int:
    res = _req("reload")
    print(f"reloaded (active profile: {res['profile']})")
    for w in res.get("warnings", []):
        print(f"warning: {w}", file=sys.stderr)
    return 0


def cmd_screen(args: argparse.Namespace) -> int:
    res = _req("set_screen", screen=args.screen)
    print(res["screen"])
    return 0


def cmd_color(args: argparse.Namespace) -> int:
    if len(args.rgb) == 1 and args.rgb[0].lstrip("#"):
        hx = args.rgb[0].lstrip("#")
        if len(hx) != 6:
            print("error: hex color must be RRGGBB or provide 3 integers R G B", file=sys.stderr)
            return 1
        rgb = [int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)]
    elif len(args.rgb) == 3:
        rgb = [int(x) for x in args.rgb]
    else:
        print("error: provide R G B (0-255) or #RRGGBB", file=sys.stderr)
        return 1
    res = _req("set_color", color=rgb, save=args.save)
    r, g, b = res["color"]
    print(f"rgb({r}, {g}, {b})")
    return 0


def cmd_backlight(args: argparse.Namespace) -> int:
    val = "toggle" if args.state == "toggle" else (args.state == "on")
    res = _req("set_backlight", on=val)
    print("on" if res["backlight"] else "off")
    return 0


def cmd_brightness(args: argparse.Namespace) -> int:
    res = _req("set_brightness", brightness=args.percent, save=args.save)
    print(f"{res['brightness']}%")
    return 0


def cmd_clock(args: argparse.Namespace) -> int:
    val: str | bool = "toggle" if args.format == "toggle" else (args.format == "12h")
    res = _req("set_clock_12h", clock_12h=val, save=args.save)
    print("12h" if res["clock_12h"] else "24h")
    return 0


def cmd_screensaver(args: argparse.Namespace) -> int:
    res = _req("set_screensaver_effect", effect=args.effect, activate=True, save=args.save)
    print(f"screensaver ({res['effect']})")
    return 0


def cmd_pomodoro(args: argparse.Namespace) -> int:
    act = args.action
    if act.endswith("m") and act[:-1].isdigit():
        act = f"set:{act[:-1]}"
    res = _req("pomodoro", action=act, activate=True)
    rem = int(res.get("remaining_s", 0))
    state = "RUNNING" if res.get("running") else "PAUSED"
    print(f"{res.get('label', 'POMODORO')}: {rem // 60:02d}:{rem % 60:02d} [{state}]")
    return 0


def cmd_prayers(args: argparse.Namespace) -> int:
    from .lcd.prayers import PRAYER_META, PrayerState, fmt_prayer_time

    cfg = config.load()
    city = args.city or cfg.prayer_city
    try:
        res = ipc.request(
            "prayers",
            action="status",
            city=city,
            activate=True,
            save=args.save,
        )
        city = str(res.get("city", city))
    except ipc.DaemonNotRunning:
        if args.save and args.city:
            cfg.prayer_city = city
            config.save(cfg)

    st = PrayerState(city=city)
    snap = st.schedule_snapshot(clock_12h=cfg.clock_12h)
    rem = int(snap["remaining_s"])
    rh, rm, rs = rem // 3600, (rem % 3600) // 60, rem % 60
    print(f"City:   {snap['city']} (method: {snap['method']})")
    print(f"Next:   {snap['next_name']} ({snap['next_ar']}) at {snap['next_time_12h']} (-{rh:02d}:{rm:02d}:{rs:02d})")
    print("-" * 38)
    for pid, _code, en, ar, _oblig in PRAYER_META:
        mark = "*" if pid == snap["next_id"] else " "
        tm = fmt_prayer_time(snap["hours"][pid], clock_12h=cfg.clock_12h, include_ampm=cfg.clock_12h)
        print(f"{mark} {en:8s}  {tm:10s}  {ar}")
    return 0


def cmd_media(args: argparse.Namespace) -> int:
    res = _req("media", action=args.action, activate=True)
    if not res.get("title") and not res.get("artist"):
        print("Now Playing: nothing (no active MPRIS player)")
        return 0
    st = "Playing" if res.get("playing") else res.get("status", "Paused")
    pos = int(res.get("position_s", 0))
    dur = int(res.get("length_s", 0))
    t_str = f"{pos // 60}:{pos % 60:02d}" + (f" / {dur // 60}:{dur % 60:02d}" if dur > 0 else "")
    print(f"[{res.get('player', 'Media')}] {st}  ({t_str})")
    print(f"  Title : {res.get('title', '')}")
    if res.get("artist"):
        print(f"  Artist: {res.get('artist', '')}")
    return 0


def cmd_notify(args: argparse.Namespace) -> int:
    res = _req(
        "notify",
        app=args.app,
        summary=args.summary,
        body=args.body,
        urgency=args.urgency,
        progress=args.progress,
    )
    print(f"notification sent (queued: {res.get('queued', 1)})")
    return 0


def cmd_nav(args: argparse.Namespace) -> int:
    res = _req("nav", event=args.event)
    print(res["screen"])
    return 0


def _test_pattern() -> Canvas:
    c = Canvas()
    c.rect(0, 0, WIDTH, HEIGHT)
    c.rect(2, 2, WIDTH - 4, HEIGHT - 4)
    c.text_center(6, "LOGITECH G13", "8x16")
    c.text_center(24, "g13ctl LCD test 160x43", "5x8")
    for x in range(4, WIDTH - 4, 4):
        c.set(x, 35, 1)
        c.set(x + 1, 36, 1)
    return c


def cmd_lcd(args: argparse.Namespace) -> int:
    sub = args.lcd_cmd
    if sub == "text":
        _req("lcd_toast", title=args.title, line=args.line or "", seconds=args.seconds)
        return 0
    if sub == "preview":
        res = _req("lcd_frame")
        c = Canvas.from_bits(base64.b64decode(res["bits"]), res["width"], res["height"])
        print(c.to_ascii().replace(".", " "))
        return 0
    if sub == "test":
        c = _test_pattern()
        _req("lcd_frame", bits=base64.b64encode(c.to_bits()).decode(), seconds=args.seconds)
        return 0
    if sub == "image":
        c = _load_image(Path(args.path), threshold=args.threshold, invert=args.invert)
        _req("lcd_frame", bits=base64.b64encode(c.to_bits()).decode(), seconds=args.seconds)
        return 0
    if sub == "invert":
        val = "toggle" if args.state == "toggle" else (args.state == "on")
        res = _req("set_lcd_invert", invert=val, save=args.save)
        print("inverted" if res["lcd_invert"] else "normal")
        return 0
    return 1


def _load_image(path: Path, threshold: int = 128, invert: bool = False) -> Canvas:
    c = Canvas()
    raw = path.read_bytes()
    # Support Netpbm P1/P4 (PBM) or P5 (PGM) directly without Pillow
    if raw[:2] in (b"P4", b"P5"):
        magic = raw[:2]
        idx = 2
        tokens: list[bytes] = []
        need = 2 if magic == b"P4" else 3
        while len(tokens) < need:
            while idx < len(raw) and raw[idx:idx + 1] in (b" ", b"\t", b"\r", b"\n"):
                idx += 1
            if idx < len(raw) and raw[idx:idx + 1] == b"#":
                while idx < len(raw) and raw[idx:idx + 1] != b"\n":
                    idx += 1
                continue
            start = idx
            while idx < len(raw) and raw[idx:idx + 1] not in (b" ", b"\t", b"\r", b"\n"):
                idx += 1
            tokens.append(raw[start:idx])
        idx += 1  # single whitespace byte before raster
        w, h = int(tokens[0]), int(tokens[1])
        body = raw[idx:]
        for y in range(min(HEIGHT, h)):
            for x in range(min(WIDTH, w)):
                if magic == b"P4":
                    row_bytes = (w + 7) // 8
                    bit = (body[y * row_bytes + (x >> 3)] >> (7 - (x & 7))) & 1
                else:
                    bit = 1 if body[y * w + x] >= threshold else 0
                if invert:
                    bit ^= 1
                c.set(x, y, bit)
        return c

    try:
        from PIL import Image
    except ImportError:
        print("error: python-pillow is required for PNG/JPEG images (or pass a .pbm/.pgm file)", file=sys.stderr)
        raise SystemExit(1) from None
    im = Image.open(path).convert("L").resize((WIDTH, HEIGHT))
    px = im.load()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            bit = 1 if px[x, y] >= threshold else 0
            if invert:
                bit ^= 1
            c.set(x, y, bit)
    return c


def cmd_monitor(_args: argparse.Namespace) -> int:
    try:
        with ipc.Client() as client:
            print("Monitoring G13 events (Ctrl+C to stop)...")
            for ev in client.events():
                t = ev.get("event")
                if t == "key":
                    state = "DOWN" if ev["pressed"] else "UP  "
                    print(f"key     {ev['key']:12s} {state}")
                elif t == "stick":
                    print(f"stick   x={ev['x']:+.2f} y={ev['y']:+.2f}")
                elif t == "profile":
                    print(f"profile {ev['profile']} (auto={ev['auto']})")
                elif t == "macro_saved":
                    print(f"macro   {ev['key']} saved ({len(ev['steps'])} steps)")
    except ipc.DaemonNotRunning as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    ok = True

    def check(label: str, passed: bool, detail: str = "", required: bool = True) -> None:
        nonlocal ok
        if not passed and required:
            ok = False
        sym = "OK  " if passed else ("WARN" if not required else "MISS")
        print(f"[{sym}] {label}" + (f" — {detail}" if detail else ""))

    p = device.find_g13()
    check("G13 USB device", p is not None, p.hid_sysfs if p else "not plugged in", required=False)
    if p:
        for label, node, mode in (
            ("Keys evdev readable", p.keys_event, os.R_OK),
            ("Stick evdev readable", p.stick_event, os.R_OK),
            ("LCD hidraw writable", p.hidraw, os.W_OK),
        ):
            check(label, bool(node and os.access(node, mode)), node or "missing")
        bl = p.leds.get("kbd_backlight")
        led_sys = bool(bl and os.access(os.path.join(bl, "multi_intensity"), os.W_OK))
        led_hid = bool(p.hidraw and os.access(p.hidraw, os.R_OK | os.W_OK))
        check("LEDs controllable", led_sys or led_hid, "via hidraw + sysfs" if led_sys else ("via hidraw" if led_hid else "missing"))

    check("/dev/uinput writable", os.access("/dev/uinput", os.W_OK), "/dev/uinput")
    check("udev rule installed", Path("/etc/udev/rules.d/70-g13ctl.rules").exists(), "/etc/udev/rules.d/70-g13ctl.rules")

    try:
        import evdev  # noqa: F401
        has_evdev = True
    except ImportError:
        has_evdev = False
    check("python-evdev installed", has_evdev)

    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Adw, Gtk, Pango, PangoCairo  # noqa: F401
        has_gui = True
    except Exception:
        has_gui = False
    check("GTK4 / libadwaita / PangoCairo", has_gui, "GUI & Arabic RTL shaping", required=False)

    svc = Path.home() / ".config" / "systemd" / "user" / "g13ctld.service"
    check("systemd user service installed", svc.exists(), str(svc), required=False)

    if not ok:
        root_dir = Path(__file__).resolve().parents[2]
        inst = root_dir / "install.sh"
        setup = root_dir / "scripts" / "setup-system.sh"
        if inst.exists():
            print(f"\nTo complete installation & system setup, run:\n  {inst}")
        else:
            print(f"\nTo complete one-time system setup, run:\n  sudo {setup}")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="g13ctl", description="Control the Logitech G13 daemon")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("status", help="show daemon and device status")
    sp.add_argument("-j", "--json", action="store_true", help="output JSON")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("profile", help="list profiles or switch to <name> (or 'next')")
    sp.add_argument("name", nargs="?", help="profile name or 'next'")
    sp.set_defaults(func=cmd_profile)

    sp = sub.add_parser("reload", help="reload ~/.config/g13ctl/config.toml")
    sp.set_defaults(func=cmd_reload)

    sp = sub.add_parser("screen", help="switch LCD screen")
    sp.add_argument("screen", choices=config.LCD_TARGETS)
    sp.set_defaults(func=cmd_screen)

    sp = sub.add_parser("color", help="set RGB backlight color (R G B or #RRGGBB)")
    sp.add_argument("rgb", nargs="+")
    sp.add_argument("-s", "--save", action="store_true", help="save to current profile")
    sp.set_defaults(func=cmd_color)

    sp = sub.add_parser("backlight", help="turn backlight on/off/toggle")
    sp.add_argument("state", nargs="?", default="toggle", choices=["on", "off", "toggle"])
    sp.set_defaults(func=cmd_backlight)

    sp = sub.add_parser("brightness", help="set RGB backlight brightness (0-100%%)")
    sp.add_argument("percent", type=int, help="brightness 0..100")
    sp.add_argument("-s", "--save", action="store_true", help="save to current profile")
    sp.set_defaults(func=cmd_brightness)

    sp = sub.add_parser("clock", help="set clock format (12h, 24h, or toggle)")
    sp.add_argument("format", nargs="?", default="toggle", choices=["12h", "24h", "toggle"])
    sp.add_argument("-s", "--save", action="store_true", help="save to config.toml")
    sp.set_defaults(func=cmd_clock)

    sp = sub.add_parser("screensaver", help="show the LCD screensaver and choose its effect")
    sp.add_argument("effect", nargs="?", default="auto", choices=config.SCREENSAVER_EFFECTS)
    sp.add_argument("-s", "--save", action="store_true", help="save effect to config.toml")
    sp.set_defaults(func=cmd_screensaver)

    sp = sub.add_parser("pomodoro", help="switch to Pomodoro screen and control timer")
    sp.add_argument(
        "action",
        nargs="?",
        default="toggle",
        choices=[
            "toggle", "start", "pause", "reset", "skip", "prev", "preset",
            "+1", "-1", "+5", "-5",
            "15m", "20m", "25m", "30m", "45m", "60m",
            "status",
        ],
    )
    sp.set_defaults(func=cmd_pomodoro)

    sp = sub.add_parser("prayers", help="show today's prayer timetable (and switch the LCD to it)")
    sp.add_argument("-c", "--city", choices=config.PRAYER_CITIES, help="set city preset (e.g. Cairo, Makkah, Dubai)")
    sp.add_argument("-s", "--save", action="store_true", help="save city preset to config.toml")
    sp.set_defaults(func=cmd_prayers)

    sp = sub.add_parser("media", help="switch to Now Playing screen and control media playback")
    sp.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "toggle", "next", "prev", "vol-up", "vol-down"],
    )
    sp.set_defaults(func=cmd_media)

    sp = sub.add_parser("nav", help="send a stick navigation event to the LCD (as in 'lcd' stick mode)")
    sp.add_argument("event", choices=["up", "down", "left", "right", "click"])
    sp.set_defaults(func=cmd_nav)

    sp = sub.add_parser("notify", help="send a rich notification to the G13 LCD")
    sp.add_argument("summary", help="notification title / summary")
    sp.add_argument("body", nargs="?", default="", help="notification body text")
    sp.add_argument("-a", "--app", default="g13ctl", help="application name (e.g. Telegram, Spotify)")
    sp.add_argument("-u", "--urgency", type=int, default=1, choices=[0, 1, 2], help="0=low, 1=normal, 2=critical")
    sp.add_argument("-p", "--progress", type=int, default=None, help="optional progress bar 0..100")
    sp.set_defaults(func=cmd_notify)

    sp = sub.add_parser("lcd", help="LCD utilities (text, image, test, preview)")
    lsub = sp.add_subparsers(dest="lcd_cmd", required=True)

    lt = lsub.add_parser("text", help="show a message box on the LCD")
    lt.add_argument("title")
    lt.add_argument("line", nargs="?", default="")
    lt.add_argument("-t", "--seconds", type=float, default=3.0)

    li = lsub.add_parser("image", help="display a 160x43 image on the LCD")
    li.add_argument("path")
    li.add_argument("-t", "--seconds", type=float, default=5.0)
    li.add_argument("--threshold", type=int, default=128)
    li.add_argument("--invert", action="store_true")

    ltest = lsub.add_parser("test", help="display a 160x43 alignment test pattern")
    ltest.add_argument("-t", "--seconds", type=float, default=5.0)

    linv = lsub.add_parser("invert", help="invert LCD pixel polarity (bright vs dark background)")
    linv.add_argument("state", nargs="?", default="toggle", choices=["on", "off", "toggle"])
    linv.add_argument("-s", "--save", action="store_true", help="save to config.toml")

    lsub.add_parser("preview", help="print the current LCD frame in the terminal")
    sp.set_defaults(func=cmd_lcd)

    sp = sub.add_parser("monitor", help="stream live key and stick events")
    sp.set_defaults(func=cmd_monitor)

    sp = sub.add_parser("doctor", help="check permissions, udev rules and dependencies")
    sp.set_defaults(func=cmd_doctor)

    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
