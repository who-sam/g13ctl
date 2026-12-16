"""Astronomical Islamic prayer times engine and 160x43 LCD HUD renderer."""

from __future__ import annotations

import datetime
import math
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from .canvas import HEIGHT, WIDTH, Canvas, font

ICON_CRESCENT = [
    "..111..",
    ".111...",
    "111....",
    "111...1",
    "111....",
    ".111...",
    "..111..",
]


@dataclass(frozen=True)
class CalcMethod:
    id: str
    name: str
    fajr_angle: float
    isha_angle: float = 0.0
    isha_mins: float = 0.0  # >0 means fixed minutes after Maghrib (e.g. Umm al-Qura)
    asr_factor: int = 1     # 1 = Shafi'i / Maliki / Hanbali, 2 = Hanafi


METHODS: dict[str, CalcMethod] = {
    "egypt": CalcMethod("egypt", "Egyptian General Authority", 19.5, 17.5),
    "umm_al_qura": CalcMethod("umm_al_qura", "Umm al-Qura (Makkah)", 18.5, 0.0, 90.0),
    "mwl": CalcMethod("mwl", "Muslim World League", 18.0, 17.0),
    "isna": CalcMethod("isna", "ISNA (North America)", 15.0, 15.0),
    "karachi": CalcMethod("karachi", "Univ. of Islamic Sciences, Karachi", 18.0, 18.0),
    "turkey": CalcMethod("turkey", "Diyanet (Turkey)", 18.0, 17.0),
    "gulf": CalcMethod("gulf", "Gulf Region", 19.5, 0.0, 90.0),
}


@dataclass(frozen=True)
class CityPreset:
    name: str
    label: str
    lat: float
    lon: float
    method: str


CITY_PRESETS: list[CityPreset] = [
    CityPreset("Cairo", "CAIRO", 30.0444, 31.2357, "egypt"),
    CityPreset("Alexandria", "ALEX", 31.2001, 29.9187, "egypt"),
    CityPreset("Makkah", "MAKKAH", 21.4225, 39.8262, "umm_al_qura"),
    CityPreset("Madinah", "MADINAH", 24.4672, 39.6112, "umm_al_qura"),
    CityPreset("Riyadh", "RIYADH", 24.7136, 46.6753, "umm_al_qura"),
    CityPreset("Jerusalem", "AL-QUDS", 31.7683, 35.2137, "mwl"),
    CityPreset("Dubai", "DUBAI", 25.2048, 55.2708, "gulf"),
    CityPreset("Doha", "DOHA", 25.2854, 51.5310, "gulf"),
    CityPreset("Kuwait", "KUWAIT", 29.3759, 47.9774, "gulf"),
    CityPreset("Amman", "AMMAN", 31.9454, 35.9284, "mwl"),
    CityPreset("Istanbul", "ISTANBUL", 41.0082, 28.9784, "turkey"),
    CityPreset("London", "LONDON", 51.5074, -0.1278, "mwl"),
    CityPreset("New York", "NEW YORK", 40.7128, -74.0060, "isna"),
]

CITY_MAP: dict[str, CityPreset] = {c.name.lower(): c for c in CITY_PRESETS}
CITY_NAMES: list[str] = [c.name for c in CITY_PRESETS]

# (id, 3-letter card code, full English name, Arabic name, is_obligatory_5)
PRAYER_META: list[tuple[str, str, str, str, bool]] = [
    ("fajr", "FJR", "FAJR", "الفجر", True),
    ("sunrise", "SHQ", "SHURUQ", "الشروق", False),
    ("dhuhr", "DHR", "DHUHR", "الظهر", True),
    ("asr", "ASR", "ASR", "العصر", True),
    ("maghrib", "MGH", "MAGHRIB", "المغرب", True),
    ("isha", "ISH", "ISHA", "العشاء", True),
]

FIVE_PRAYERS: list[tuple[str, str, str, str]] = [
    (pid, code, en, ar) for pid, code, en, ar, oblig in PRAYER_META if oblig
]


def detect_default_city() -> str:
    """Detect a sensible default city preset from /etc/localtime if possible."""
    try:
        target = os.path.realpath("/etc/localtime").lower()
        if "egypt" in target or "cairo" in target:
            return "Cairo"
        if "riyadh" in target:
            return "Riyadh"
        if "dubai" in target:
            return "Dubai"
        if "qatar" in target or "doha" in target:
            return "Doha"
        if "kuwait" in target:
            return "Kuwait"
        if "amman" in target:
            return "Amman"
        if "jerusalem" in target or "gaza" in target or "hebron" in target:
            return "Jerusalem"
        if "istanbul" in target:
            return "Istanbul"
        if "london" in target:
            return "London"
        if "new_york" in target:
            return "New York"
    except OSError:
        pass
    return "Cairo"


def get_city_preset(name: str) -> CityPreset:
    return CITY_MAP.get(name.strip().lower(), CITY_PRESETS[0])


def local_tz_offset_hours(dt: datetime.datetime | None = None) -> float:
    if dt is None:
        dt = datetime.datetime.now().astimezone()
    elif dt.tzinfo is None:
        dt = dt.astimezone()
    off = dt.utcoffset()
    return (off.total_seconds() / 3600.0) if off is not None else 0.0


def compute_prayer_hours(
    date: datetime.date,
    lat: float,
    lon: float,
    tz_hours: float,
    method_id: str = "egypt",
) -> dict[str, float]:
    """Return prayer times for ``date`` as fractional hours [0..24)."""
    m = METHODS.get(method_id, METHODS["egypt"])
    yr, mo, dy = date.year, date.month, date.day
    if mo <= 2:
        yr -= 1
        mo += 12
    a = math.floor(yr / 100)
    b = 2 - a + math.floor(a / 4)
    jd = math.floor(365.25 * (yr + 4716)) + math.floor(30.6001 * (mo + 1)) + dy + b - 1524.5
    n = jd - 2451545.0

    g = math.radians((357.529 + 0.98560028 * n) % 360.0)
    q = (280.459 + 0.98564736 * n) % 360.0
    lam = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360.0)
    eps = math.radians(23.439 - 0.00000036 * n)
    ra = (math.degrees(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))) / 15.0) % 24.0
    decl = math.asin(math.sin(eps) * math.sin(lam))
    eqt = q / 15.0 - ra
    if eqt > 12:
        eqt -= 24
    elif eqt < -12:
        eqt += 24

    dhuhr = 12.0 + tz_hours - (lon / 15.0) - eqt
    lat_r = math.radians(lat)

    def hour_angle(angle_deg: float) -> float:
        alt_r = math.radians(-angle_deg)
        num = math.sin(alt_r) - math.sin(lat_r) * math.sin(decl)
        den = math.cos(lat_r) * math.cos(decl)
        cos_h = max(-1.0, min(1.0, num / den))
        return math.degrees(math.acos(cos_h)) / 15.0

    def asr_ha(factor: int) -> float:
        alt_r = math.atan(1.0 / (factor + math.tan(abs(lat_r - decl))))
        num = math.sin(alt_r) - math.sin(lat_r) * math.sin(decl)
        den = math.cos(lat_r) * math.cos(decl)
        cos_h = max(-1.0, min(1.0, num / den))
        return math.degrees(math.acos(cos_h)) / 15.0

    fajr = dhuhr - hour_angle(m.fajr_angle)
    sunrise = dhuhr - hour_angle(0.833)
    asr = dhuhr + asr_ha(m.asr_factor)
    maghrib = dhuhr + hour_angle(0.833)
    isha = (maghrib + m.isha_mins / 60.0) if m.isha_mins > 0 else (dhuhr + hour_angle(m.isha_angle))
    return {
        "fajr": fajr,
        "sunrise": sunrise,
        "dhuhr": dhuhr,
        "asr": asr,
        "maghrib": maghrib,
        "isha": isha,
    }


def hours_to_hm(h: float) -> tuple[int, int]:
    total_m = int(round(h * 60.0)) % (24 * 60)
    return total_m // 60, total_m % 60


def fmt_prayer_time(h: float, clock_12h: bool = True, include_ampm: bool = True) -> str:
    hh, mm = hours_to_hm(h)
    if clock_12h:
        ampm = "AM" if hh < 12 else "PM"
        h12 = hh % 12 or 12
        return f"{h12:02d}:{mm:02d} {ampm}" if include_ampm else f"{h12:02d}:{mm:02d}"
    return f"{hh:02d}:{mm:02d}"


@dataclass
class PrayerState:
    city: str = "Cairo"
    selected_idx: int | None = None  # 0..4 while browsing with ◄ / ►; None = follow next prayer
    selected_until: float = 0.0
    _last_notified_key: str = ""

    def set_city(self, city_name: str) -> CityPreset:
        preset = get_city_preset(city_name)
        self.city = preset.name
        return preset

    def cycle_city(self, delta: int) -> CityPreset:
        preset = get_city_preset(self.city)
        idx = (CITY_NAMES.index(preset.name) + delta) % len(CITY_NAMES)
        self.city = CITY_NAMES[idx]
        return CITY_PRESETS[idx]

    def move_selection(self, delta: int, active_idx: int, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        base = active_idx if (self.selected_idx is None or now >= self.selected_until) else self.selected_idx
        self.selected_idx = max(0, min(4, base + delta))
        self.selected_until = now + 8.0
        return self.selected_idx

    def clear_selection(self) -> None:
        self.selected_idx = None
        self.selected_until = 0.0

    def move(self, delta: int, now: float | None = None) -> None:
        """◄ / ►: browse the five prayers (returns to the upcoming one after 8 s)."""
        self.move_selection(delta, self.schedule_snapshot()["next_idx"], now)

    def activate(self, now: float | None = None) -> None:
        """Click: jump back to the upcoming prayer."""
        self.clear_selection()

    def schedule_snapshot(self, dt: datetime.datetime | None = None, clock_12h: bool = True) -> dict:
        if dt is None:
            dt = datetime.datetime.now().astimezone()
        elif dt.tzinfo is None:
            dt = dt.astimezone()
        preset = get_city_preset(self.city)
        tz_h = local_tz_offset_hours(dt)
        today = dt.date()
        hrs = compute_prayer_hours(today, preset.lat, preset.lon, tz_h, preset.method)

        now_sec = dt.hour * 3600 + dt.minute * 60 + dt.second
        five_secs: list[int] = []
        for pid, _, _, _ in FIVE_PRAYERS:
            hh, mm = hours_to_hm(hrs[pid])
            five_secs.append(hh * 3600 + mm * 60)

        next_idx = 0
        rem_sec = 0
        found = False
        for i, psec in enumerate(five_secs):
            if psec > now_sec:
                next_idx = i
                rem_sec = psec - now_sec
                found = True
                break
        if not found:
            # Next prayer is tomorrow's Fajr
            next_idx = 0
            tmr = today + datetime.timedelta(days=1)
            tmr_hrs = compute_prayer_hours(tmr, preset.lat, preset.lon, tz_h, preset.method)
            f_hh, f_mm = hours_to_hm(tmr_hrs["fajr"])
            rem_sec = (24 * 3600 - now_sec) + (f_hh * 3600 + f_mm * 60)

        return {
            "city": preset.name,
            "city_label": preset.label,
            "method": preset.method,
            "hours": hrs,
            "next_idx": next_idx,
            "next_id": FIVE_PRAYERS[next_idx][0],
            "next_code": FIVE_PRAYERS[next_idx][1],
            "next_name": FIVE_PRAYERS[next_idx][2],
            "next_ar": FIVE_PRAYERS[next_idx][3],
            "next_time_12h": fmt_prayer_time(hrs[FIVE_PRAYERS[next_idx][0]], clock_12h=True, include_ampm=True),
            "next_time_24h": fmt_prayer_time(hrs[FIVE_PRAYERS[next_idx][0]], clock_12h=False, include_ampm=False),
            "remaining_s": rem_sec,
            "five_secs": five_secs,
            "now_sec": now_sec,
            "date_str": today.isoformat(),
        }

    def check_adhan_trigger(
        self,
        dt: datetime.datetime | None = None,
        on_adhan: Callable[[str, str], None] | None = None,
    ) -> bool:
        """Fire a notification once when the clock enters a prayer minute."""
        snap = self.schedule_snapshot(dt=dt)
        now_s = snap["now_sec"]
        for i, (pid, _code, en, ar) in enumerate(FIVE_PRAYERS):
            psec = snap["five_secs"][i]
            if 0 <= (now_s - psec) < 45:
                key = f"{snap['date_str']}:{pid}"
                if self._last_notified_key != key:
                    self._last_notified_key = key
                    t_str = fmt_prayer_time(snap["hours"][pid], clock_12h=True, include_ampm=True)
                    title = f"صلاة {ar} • {en.title()}"
                    body = f"حان الآن موعد صلاة {ar} ({t_str}) — {snap['city']}"
                    if on_adhan:
                        on_adhan(title, body)
                    try:
                        subprocess.Popen(
                            ["notify-send", "-a", "g13ctl Prayers", title, body],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    except OSError:
                        pass
                    return True
        return False


def _draw_prayer_card(
    c: Canvas,
    x: int,
    y: int,
    w: int,
    h: int,
    title: str,
    t_str: str,
    active: bool,
) -> None:
    fg = 0 if active else 1
    if active:
        c.rect(x + 1, y, w - 2, h, fill=True, v=1)
        c.vline(x, y + 1, h - 2, 1)
        c.vline(x + w - 1, y + 1, h - 2, 1)
    else:
        c.hline(x + 1, y, w - 2, 1)
        c.hline(x + 1, y + h - 1, w - 2, 1)
        c.vline(x, y + 1, h - 2, 1)
        c.vline(x + w - 1, y + 1, h - 2, 1)
    tw1 = font("5x8").text_width(title)
    tw2 = font("5x8").text_width(t_str)
    c.text(x + (w - tw1) // 2, y + 1, title, "5x8", v=fg)
    c.text(x + (w - tw2) // 2, y + 9, t_str, "5x8", v=fg)


def render_prayers(
    c: Canvas,
    state: PrayerState,
    now: float,
    clock_str: str,
    clock_12h: bool = True,
    dt: datetime.datetime | None = None,
) -> None:
    """Render the 160x43 Prayer Times HUD onto ``c``."""
    snap = state.schedule_snapshot(dt=dt, clock_12h=clock_12h)
    hrs = snap["hours"]
    next_idx = snap["next_idx"]

    # Determine whether user is inspecting a specific prayer with the joystick
    if state.selected_idx is not None and now < state.selected_until:
        disp_idx = state.selected_idx
        inspecting = disp_idx != next_idx
    else:
        state.selected_idx = None
        disp_idx = next_idx
        inspecting = False

    pid, _code, en_name, ar_name = FIVE_PRAYERS[disp_idx]

    # 1. Top Header Bar (y = 0..8): Crescent + City Badge + Shaped Arabic Title + Clock
    city_lbl = snap["city_label"]
    badge_w = 12 + font("5x8").text_width(city_lbl) + 3
    c.rect(0, 0, badge_w, 9, fill=True, v=1)
    for ry, row in enumerate(ICON_CRESCENT):
        for rx, bit in enumerate(row):
            if bit == "1":
                c.set(2 + rx, 1 + ry, 0)
    c.text(11, 0, city_lbl, "5x8", v=0)

    cw = font("5x8").text_width(clock_str)
    c.text(WIDTH - 1 - cw, 0, clock_str, "5x8")

    mid_x = badge_w + 2
    mid_w = max(20, (WIDTH - 2 - cw) - mid_x)
    c.pango_text(mid_x, -2, f"صلاة {ar_name}", width=mid_w, font_desc="Noto Sans Arabic UI Bold 8", center=True)
    c.hline(0, 9, WIDTH, 1)

    # 2. Hero Countdown Row (y = 11..21)
    target_t = fmt_prayer_time(hrs[pid], clock_12h=clock_12h, include_ampm=clock_12h)
    # (the highlighted card below shows whether this is the upcoming prayer or a browsed one)
    c.text(1, 12, f"{en_name} {target_t}", "5x8")

    if disp_idx == next_idx:
        rem = snap["remaining_s"]
    else:
        diff = snap["five_secs"][disp_idx] - snap["now_sec"]
        if diff < 0:
            diff += 24 * 3600
        rem = diff

    rh = rem // 3600
    rm = (rem % 3600) // 60
    rs = rem % 60
    cd_str = f"-{rh:02d}:{rm:02d}:{rs:02d}"
    cd_w = font("5x8").text_width(cd_str) + 6
    cd_x = WIDTH - cd_w
    c.rect(cd_x + 1, 11, cd_w - 2, 11, fill=True, v=1)
    c.vline(cd_x, 12, 9, 1)
    c.vline(cd_x + cd_w - 1, 12, 9, 1)
    c.text(cd_x + 3, 11, cd_str, "5x8", v=0)

    # 3. Bottom 5-Prayer Schedule Strip (y = 24..42, h = 19)
    for i, (p_id, p_code, _p_en, _p_ar) in enumerate(FIVE_PRAYERS):
        px = i * 32
        w = 32 if i == 4 else 31
        tm_short = fmt_prayer_time(hrs[p_id], clock_12h=clock_12h, include_ampm=False)
        _draw_prayer_card(c, px, 24, w, 19, p_code, tm_short, active=(i == disp_idx))
