"""Prayer-time accuracy (vs. the praytimes.org algorithm), high latitudes and DST."""

from __future__ import annotations

import datetime
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from g13ctl.lcd import canvas, prayers
from g13ctl.lcd.canvas import Canvas
from g13ctl.lcd.prayers import PrayerState, compute_prayer_hours, fmt_prayer_time, get_city_preset


def _times(city: str, date: datetime.date, tz: float) -> dict[str, str]:
    p = get_city_preset(city)
    hrs = compute_prayer_hours(date, p.lat, p.lon, tz, p.method)
    return {k: fmt_prayer_time(v, clock_12h=False) for k, v in hrs.items()}


class TestPrayerTimes(unittest.TestCase):
    def test_cairo_egyptian_method(self):
        # reference: praytimes.org v2.3, Egyptian General Authority (19.5 / 17.5)
        self.assertEqual(
            _times("Cairo", datetime.date(2026, 12, 16), 2),
            {"fajr": "05:11", "sunrise": "06:44", "dhuhr": "11:51", "asr": "14:39", "maghrib": "16:57", "isha": "18:20"},
        )
        self.assertEqual(
            _times("Cairo", datetime.date(2026, 3, 20), 2),
            {"fajr": "04:32", "sunrise": "05:59", "dhuhr": "12:03", "asr": "15:30", "maghrib": "18:06", "isha": "19:24"},
        )

    def test_umm_al_qura_isha_is_90_minutes_after_maghrib(self):
        t = _times("Makkah", datetime.date(2026, 6, 21), 3)
        self.assertEqual((t["fajr"], t["maghrib"], t["isha"]), ("04:11", "19:06", "20:36"))

    def test_london_summer_high_latitude(self):
        # the sun never reaches 18 / 17 degrees below the horizon: Fajr and Isha used to
        # collapse onto solar midnight (both 01:02); angle-based rule gives 02:31 / 23:27
        t = _times("London", datetime.date(2026, 6, 21), 1)
        self.assertEqual((t["fajr"], t["sunrise"], t["maghrib"], t["isha"]), ("02:31", "04:43", "21:22", "23:27"))
        p = get_city_preset("London")
        hrs = compute_prayer_hours(datetime.date(2026, 6, 21), p.lat, p.lon, 1, p.method)
        order = [hrs[k] for k in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")]
        self.assertEqual(order, sorted(order))

    def test_countdown_across_dst_change(self):
        st = PrayerState(city="London")
        tz = ZoneInfo("Europe/London")
        # 23:00 GMT on the night clocks go forward: Fajr 04:46 BST = 03:46 GMT -> 4h46m away
        snap = st.schedule_snapshot(datetime.datetime(2026, 3, 28, 23, 0, tzinfo=tz))
        self.assertEqual(snap["next_id"], "fajr")
        self.assertEqual(snap["next_time_24h"], "04:46")
        self.assertEqual(snap["remaining_s"], 4 * 3600 + 46 * 60)
        snap = st.schedule_snapshot(datetime.datetime(2026, 3, 29, 0, 30, tzinfo=tz))
        self.assertEqual(snap["remaining_s"], 3 * 3600 + 16 * 60)

    def test_next_prayer_today(self):
        st = PrayerState(city="Cairo")
        tz = datetime.timezone(datetime.timedelta(hours=2))
        snap = st.schedule_snapshot(datetime.datetime(2026, 12, 16, 12, 0, tzinfo=tz))
        self.assertEqual(snap["next_id"], "asr")
        self.assertEqual(snap["remaining_s"], 2 * 3600 + 39 * 60)


class TestPrayerScreenWithoutPango(unittest.TestCase):
    def test_header_falls_back_to_english_name(self):
        st = PrayerState(city="Cairo")
        dt = datetime.datetime(2026, 12, 16, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2)))
        with mock.patch.object(prayers, "pango_available", return_value=False), mock.patch.object(
            canvas, "_pango_context", return_value=None
        ):
            c = Canvas()
            prayers.render_prayers(c, st, now=0.0, clock_str="12:00 PM", dt=dt)
        # the header (rows 0..8) between the city badge and the clock shows "ASR", no '?' boxes
        q = Canvas()
        q.text(0, 0, "?")
        header = [[c.get(x, y) for x in range(60, 115)] for y in range(9)]
        self.assertTrue(any(any(r) for r in header))
        qmark = [[q.get(x, y) for x in range(5)] for y in range(9)]
        windows = [[row[i : i + 5] for row in header] for i in range(len(header[0]) - 4)]
        self.assertNotIn(qmark, windows)


if __name__ == "__main__":
    unittest.main()
