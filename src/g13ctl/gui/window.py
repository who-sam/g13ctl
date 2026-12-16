"""Clean, minimal GTK4 / libadwaita window for g13ctl-gui."""

from __future__ import annotations

import base64
import copy
import subprocess
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from .. import config, ipc, keys as K, media, stats  # noqa: E402
from ..device import find_g13  # noqa: E402
from ..lcd.canvas import Canvas  # noqa: E402
from ..lcd.device import LCD  # noqa: E402
from ..lcd.nav import StickNav  # noqa: E402
from ..lcd.screens import ProfileInfo, ScreenManager  # noqa: E402
from ..leds import LEDs  # noqa: E402
from ..notifications import Notification  # noqa: E402
from .binding_dialog import BindingEditor  # noqa: E402
from .keypad_widget import KeypadWidget  # noqa: E402
from .lcd_preview import LcdPreview  # noqa: E402

COLOR_PRESETS: list[tuple[str, tuple[int, int, int]]] = [
    ("Green", (90, 255, 110)),
    ("Red", (255, 42, 56)),
    ("Cyan", (0, 229, 255)),
    ("Amber", (255, 179, 0)),
    ("Violet", (185, 85, 255)),
    ("Blue", (70, 140, 255)),
    ("White", (255, 255, 255)),
]

SCREEN_META: list[tuple[str, str]] = [
    ("stats", "Stats"),
    ("clock", "Clock"),
    ("media", "Media"),
    ("profile", "Profile"),
    ("pomodoro", "Pomodoro"),
    ("prayers", "Prayers"),
    ("screensaver", "Screensaver"),
]

EFFECT_META: list[tuple[str, str]] = [
    ("auto", "Auto Cycle All"),
    ("samurai", "Vagabond (All 3 Scenes)"),
    ("musashi_field", "Musashi in Field"),
    ("musashi_rain", "Musashi in Rain"),
    ("musashi_zen", "Musashi Meditating"),
    ("rain", "Matrix Rain"),
    ("scan", "Laser Scan"),
    ("wave", "Star Wave"),
    ("swarm", "Swarm"),
    ("bounce", "Bounce"),
]

STICK_MODE_TITLES: list[str] = [
    "LCD Navigation (Default)",
    "Mouse Cursor",
    "WASD Keys",
    "Arrow Keys",
    "Disabled (Off)",
]


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title="Logitech G13 (g13ctl)")
        self.set_default_size(1160, 740)

        self.cfg = config.load()
        self.current_profile_name = self.cfg.default_profile
        self.selected_key = "G1"
        self.daemon_online = False
        self._updating_ui = False
        self._stop_ipc = False

        # Local screen renderer & direct hidraw fallback when daemon is offline
        self._local_screens = ScreenManager(
            screen=self.cfg.lcd_screen,
            notif_timeout=float(self.cfg.notifications.timeout),
            clock_12h=self.cfg.clock_12h,
            screensaver_effect=self.cfg.screensaver_effect,
            prayer_city=self.cfg.prayer_city,
            rotation=self.cfg.rotation(),
        )
        self._local_nav = StickNav()
        self._local_stats = stats.Stats()
        self._last_stats_sample = 0.0
        self._last_media_sample = 0.0
        self._direct_lcd: LCD | None = None
        self._direct_stick_xy: list[float] = [0.0, 0.0]

        # Root ToastOverlay + ToolbarView
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self.toast_overlay.set_child(toolbar_view)

        # -- HeaderBar with centered ViewSwitcher ---------------------------
        hbar = Adw.HeaderBar()
        toolbar_view.add_top_bar(hbar)

        # Left of HeaderBar: Profile selector + M1..M3 bank buttons
        prof_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        prof_lbl = Gtk.Label(label="Profile")
        prof_lbl.add_css_class("dim-label")
        prof_bar.append(prof_lbl)

        self.profile_dd = Gtk.DropDown.new_from_strings(list(self.cfg.profiles.keys()))
        self.profile_dd.connect("notify::selected", self._on_profile_dd_changed)
        prof_bar.append(self.profile_dd)

        m_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        m_box.add_css_class("linked")
        self.m_header_btns: list[Gtk.Button] = []
        for i in range(3):
            mb = Gtk.Button(label=f"M{i + 1}")
            mb.set_tooltip_text(f"Switch to M{i + 1} profile slot")
            mb.connect("clicked", lambda _b, idx=i: self._activate_m_slot(idx))
            m_box.append(mb)
            self.m_header_btns.append(mb)
        prof_bar.append(m_box)
        hbar.pack_start(prof_bar)

        # Center of HeaderBar: ViewStack + ViewSwitcher
        self.view_stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self.view_stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        hbar.set_title_widget(switcher)

        # Right of HeaderBar: Follow keypress + Live Status Pill
        self.status_btn = Gtk.Button(label="● Checking…")
        self.status_btn.add_css_class("status-offline")
        self.status_btn.set_tooltip_text("Click to start or restart g13ctld background service")
        self.status_btn.connect("clicked", self._on_start_daemon)
        hbar.pack_end(self.status_btn)

        self.follow_toggle = Gtk.ToggleButton(label="Follow G13")
        self.follow_toggle.set_active(True)
        self.follow_toggle.set_tooltip_text("Pressing a physical key on the G13 selects it in the GUI")
        hbar.pack_end(self.follow_toggle)

        # Build the 3 pages
        self._build_keypad_tab()
        self._build_lcd_tab()
        self._build_profile_tab()

        toolbar_view.set_content(self.view_stack)

        # Populate initial state
        self._sync_profile_dropdown()
        self._load_general_into_ui()
        self._load_profile_into_ui(self.current_profile_name)

        # Start IPC worker + direct evdev fallback + 15 FPS local preview loop
        self._ipc_thread = threading.Thread(target=self._ipc_worker, daemon=True)
        self._ipc_thread.start()
        self._evdev_thread = threading.Thread(target=self._direct_evdev_worker, daemon=True)
        self._evdev_thread.start()
        GLib.timeout_add(65, self._local_lcd_tick)

    @property
    def profile(self) -> config.Profile:
        return self.cfg.profiles[self.current_profile_name]

    # ======================================================================
    # TAB 1: Keypad (Clean Hardware Deck + Inspector Sidebar)
    # ======================================================================
    def _build_keypad_tab(self) -> None:
        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)

        # Left Stage: Full-height G13 Hardware Deck (no redundant toolbars)
        left_stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left_stage.set_hexpand(True)
        left_stage.set_vexpand(True)
        left_stage.set_margin_top(12)
        left_stage.set_margin_bottom(12)
        left_stage.set_margin_start(12)
        left_stage.set_margin_end(12)

        deck_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        deck_card.add_css_class("studio-card")
        deck_card.set_hexpand(True)
        deck_card.set_vexpand(True)

        self.keypad = KeypadWidget(
            on_key_selected=self._on_key_selected,
            on_key_cleared=self._on_key_quick_cleared,
            on_lcd_clicked=self._on_deck_lcd_clicked,
            on_m_slot_clicked=self._activate_m_slot,
            on_stick_clicked=lambda: self.view_stack.set_visible_child_name("profile"),
        )
        deck_card.append(self.keypad)
        left_stage.append(deck_card)
        split.append(left_stage)

        # Right Stage: Inspector Sidebar (390px) + Quick Stick Mode Bar
        inspector_scroll = Gtk.ScrolledWindow()
        inspector_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        inspector_scroll.set_min_content_width(390)
        inspector_scroll.set_max_content_width(410)
        inspector_scroll.add_css_class("inspector-card")

        sidebar_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.editor = BindingEditor(on_apply=self._on_binding_applied)
        sidebar_col.append(self.editor)

        sidebar_col.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Quick Thumbstick Mode bar right in the sidebar so the user always sees it
        stick_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        stick_lbl = Gtk.Label(label="Thumbstick:", xalign=0, hexpand=True)
        stick_lbl.add_css_class("dim-label")
        stick_bar.append(stick_lbl)

        self.quick_stick_dd = Gtk.DropDown.new_from_strings(
            [config.STICK_MODE_LABELS[m] for m in config.STICK_MODES]
        )
        self.quick_stick_dd.set_tooltip_text(
            "Default is LCD Navigation (▲▼ screens, ◄► select, click = activate). "
            "Switch to Mouse / WASD / Arrows for games."
        )
        self.quick_stick_dd.connect("notify::selected", self._on_quick_stick_changed)
        stick_bar.append(self.quick_stick_dd)
        sidebar_col.append(stick_bar)

        inspector_scroll.set_child(sidebar_col)
        split.append(inspector_scroll)

        self.view_stack.add_titled_with_icon(
            split,
            "keypad",
            "Keypad",
            "input-gaming-symbolic",
        )

    # ======================================================================
    # TAB 2: LCD (Live Preview, Unified D-Pad, Rotation & Screen Settings)
    # ======================================================================
    def _build_lcd_tab(self) -> None:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp(maximum_size=820)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(16)
        box.set_margin_bottom(24)
        box.set_margin_start(16)
        box.set_margin_end(16)
        clamp.set_child(box)
        scroll.set_child(clamp)

        # 1. Live 160x43 LCD Preview + Active Screen Bar + Unified Navigation
        hero_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        hero_card.add_css_class("studio-card")
        hero_card.set_halign(Gtk.Align.FILL)

        self.lcd_preview = LcdPreview(scale=4)
        hero_card.append(self.lcd_preview)

        # Segmented Active Screen bar
        scr_linked = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        scr_linked.add_css_class("linked")
        scr_linked.set_halign(Gtk.Align.CENTER)
        self.screen_btns: dict[str, Gtk.ToggleButton] = {}
        first_scr: Gtk.ToggleButton | None = None
        for s_id, s_title in SCREEN_META:
            tb = Gtk.ToggleButton(label=s_title)
            if first_scr is not None:
                tb.set_group(first_scr)
            else:
                first_scr = tb
            tb.connect("toggled", self._on_screen_btn_toggled, s_id)
            scr_linked.append(tb)
            self.screen_btns[s_id] = tb
        hero_card.append(scr_linked)

        # Unified Stick Navigation controls (works identically on every screen)
        nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        nav_row.set_halign(Gtk.Align.CENTER)

        scr_nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        scr_nav.add_css_class("linked")
        for lbl, ev in [("▲ Prev Screen", "up"), ("▼ Next Screen", "down")]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda _b, e=ev: self._send_nav(e))
            scr_nav.append(b)
        nav_row.append(scr_nav)

        item_nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        item_nav.add_css_class("linked")
        for lbl, ev, css in [
            ("◄ Left", "left", None),
            ("● Select", "click", "suggested-action"),
            ("► Right", "right", None),
        ]:
            b = Gtk.Button(label=lbl)
            if css:
                b.add_css_class(css)
            b.connect("clicked", lambda _b, e=ev: self._send_nav(e))
            item_nav.append(b)
        nav_row.append(item_nav)

        dis_btn = Gtk.Button(label="Dismiss Alert")
        dis_btn.connect("clicked", lambda _b: self._dismiss_notifications())
        nav_row.append(dis_btn)
        hero_card.append(nav_row)

        rule_lbl = Gtk.Label(
            label="Unified Joystick Rule (in LCD Mode):   ▲ / ▼ switch screen   •   ◄ / ► move highlight   •   Stick Click selects",
            xalign=0.5,
        )
        rule_lbl.add_css_class("dim-label")
        rule_lbl.add_css_class("caption")
        hero_card.append(rule_lbl)
        box.append(hero_card)

        # 2. Display and Screen Rotation
        disp_group = Adw.PreferencesGroup(
            title="Display and Screen Rotation",
            description="Configure startup screen, which screens ▲ / ▼ visits, clock format, and LCD contrast",
        )

        rot_row = Adw.ActionRow(
            title="Screens in ▲ / ▼ Rotation",
            subtitle="Toggle which screens are visited when cycling with the stick or 'next'",
        )
        rot_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        rot_box.set_valign(Gtk.Align.CENTER)
        self.rot_toggles: dict[str, Gtk.ToggleButton] = {}
        for s_id, s_title in SCREEN_META:
            tb = Gtk.ToggleButton(label=s_title)
            tb.add_css_class("preset-chip")
            tb.connect("toggled", self._on_rotation_toggled)
            rot_box.append(tb)
            self.rot_toggles[s_id] = tb
        rot_row.add_suffix(rot_box)
        disp_group.add(rot_row)

        self.def_screen_row = Adw.ComboRow(
            title="Default Startup Screen",
            subtitle="Screen shown when g13ctld starts",
        )
        self.def_screen_row.set_model(Gtk.StringList.new([t for _, t in SCREEN_META]))
        self.def_screen_row.connect("notify::selected", self._on_general_changed)
        disp_group.add(self.def_screen_row)

        self.clk_row = Adw.SwitchRow(
            title="12-Hour Clock Format (AM / PM)",
            subtitle="Use 12-hour time instead of 24-hour time across all LCD screens",
        )
        self.clk_row.connect("notify::active", self._on_general_changed)
        disp_group.add(self.clk_row)

        self.inv_row = Adw.SwitchRow(
            title="Invert LCD Polarity (Bright Background)",
            subtitle="Light up the LCD background with dark pixels",
        )
        self.inv_row.connect("notify::active", self._on_general_changed)
        disp_group.add(self.inv_row)

        box.append(disp_group)

        # 3. Screen-Specific Settings (Minimal — no duplicate navigation buttons)
        mode_group = Adw.PreferencesGroup(
            title="Screen Options",
            description="Settings for Pomodoro, Prayer Times, and Screensaver",
        )

        pomo_row = Adw.ActionRow(
            title="Pomodoro Timer",
            subtitle="Quick session control and focus duration presets (minutes)",
        )
        for lbl, act, css in [
            ("Start / Pause", "toggle", "suggested-action"),
            ("Reset", "reset", None),
            ("Skip", "skip", None),
            ("15m", "set:15", None),
            ("25m", "set:25", None),
            ("30m", "set:30", None),
            ("45m", "set:45", None),
            ("60m", "set:60", None),
        ]:
            pb = Gtk.Button(label=lbl)
            pb.set_valign(Gtk.Align.CENTER)
            if css:
                pb.add_css_class(css)
            pb.connect("clicked", lambda _b, a=act: self._pomodoro_cmd(a))
            pomo_row.add_suffix(pb)
        mode_group.add(pomo_row)

        self.prayer_city_row = Adw.ComboRow(
            title="Prayer Times City",
            subtitle="Selects coordinates and calculation authority (Egypt, Umm al-Qura, MWL, ISNA, Gulf, Turkey)",
        )
        self.prayer_city_row.set_model(Gtk.StringList.new(config.PRAYER_CITIES))
        self.prayer_city_row.connect("notify::selected", self._on_prayer_city_changed)
        mode_group.add(self.prayer_city_row)

        self.eff_row = Adw.ComboRow(
            title="Screensaver Animation",
            subtitle="20 FPS animation displayed on the Screensaver screen",
        )
        self.eff_row.set_model(Gtk.StringList.new([t for _, t in EFFECT_META]))
        self.eff_row.connect("notify::selected", self._on_effect_row_changed)
        mode_group.add(self.eff_row)

        box.append(mode_group)

        # 4. Desktop Notifications
        notif_group = Adw.PreferencesGroup(
            title="Desktop Notifications",
            description="Popup D-Bus notifications on the G13 LCD (English and Arabic RTL supported)",
        )

        self.notif_row = Adw.SwitchRow(
            title="Show Desktop Notifications on LCD",
            subtitle="Temporarily overlay incoming desktop notifications on the LCD",
        )
        self.notif_row.connect("notify::active", self._on_general_changed)
        notif_group.add(self.notif_row)

        self.timeout_row = Adw.SpinRow.new_with_range(2, 30, 1)
        self.timeout_row.set_title("Display Timeout (seconds)")
        self.timeout_row.connect("notify::value", self._on_general_changed)
        notif_group.add(self.timeout_row)

        ignore_row = Adw.ActionRow(
            title="Ignored Apps (comma-separated)",
            subtitle="Notifications from these apps will not appear on the LCD",
        )
        self.ignore_apps_entry = Gtk.Entry(placeholder_text="e.g. Spotify, Vivaldi")
        self.ignore_apps_entry.set_valign(Gtk.Align.CENTER)
        self.ignore_apps_entry.set_size_request(240, -1)
        self.ignore_apps_entry.connect("changed", self._on_general_changed)
        ignore_row.add_suffix(self.ignore_apps_entry)
        notif_group.add(ignore_row)

        test_notif_row = Adw.ActionRow(
            title="Test Notification",
            subtitle="Send a sample popup to the G13 LCD",
        )
        for lbl, app_n, summ, body in [
            ("Send Test", "g13ctl", "Logitech G13", "Desktop notifications are active."),
            ("Arabic RTL", "تيليجرام", "رسالة جديدة", "تم تفعيل دعم اللغة العربية على الشاشة"),
        ]:
            tb = Gtk.Button(label=lbl)
            tb.set_valign(Gtk.Align.CENTER)
            tb.connect("clicked", lambda _b, a=app_n, s=summ, bd=body: self._send_test_notification(a, s, bd))
            test_notif_row.add_suffix(tb)
        notif_group.add(test_notif_row)

        box.append(notif_group)

        self.view_stack.add_titled_with_icon(
            scroll,
            "lcd",
            "LCD",
            "video-display-symbolic",
        )

    # ======================================================================
    # TAB 3: Profile & Stick (Thumbstick, RGB Backlight, M-Slots, Profiles)
    # ======================================================================
    def _build_profile_tab(self) -> None:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp(maximum_size=820)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(16)
        box.set_margin_bottom(24)
        box.set_margin_start(16)
        box.set_margin_end(16)
        clamp.set_child(box)
        scroll.set_child(clamp)

        # 1. Analog Thumbstick Group
        stick_group = Adw.PreferencesGroup(
            title="Analog Thumbstick",
            description="By default (LCD Navigation), the thumbstick controls all LCD screens uniformly. Choose Mouse, WASD, Arrows, or Off when this profile needs the stick for games or desktop cursor.",
        )

        self.stick_mode_row = Adw.ComboRow(
            title="Thumbstick Mode",
            subtitle="One clear job per profile — no per-screen hijacking",
        )
        self.stick_mode_row.set_model(Gtk.StringList.new(STICK_MODE_TITLES))
        self.stick_mode_row.connect("notify::selected", self._on_profile_meta_changed)
        stick_group.add(self.stick_mode_row)

        self.dz_row = Adw.SpinRow.new_with_range(0, 80, 2)
        self.dz_row.set_title("Center Deadzone (%)")
        self.dz_row.set_subtitle("Ignore stick drift within this percentage of center")
        self.dz_row.connect("notify::value", self._on_profile_meta_changed)
        stick_group.add(self.dz_row)

        self.speed_row = Adw.SpinRow.new_with_range(0.2, 4.0, 0.1)
        self.speed_row.set_digits(1)
        self.speed_row.set_title("Mouse Cursor Speed")
        self.speed_row.set_subtitle("Used when Thumbstick Mode is Mouse Cursor")
        self.speed_row.connect("notify::value", self._on_profile_meta_changed)
        stick_group.add(self.speed_row)

        box.append(stick_group)

        # 2. RGB Backlight Group
        light_group = Adw.PreferencesGroup(
            title="RGB Backlight",
            description="Hardware LED color and brightness for this profile",
        )

        color_row = Adw.ActionRow(
            title="Backlight Color",
            subtitle="Pick a custom color or choose a preset",
        )
        swatch_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        swatch_box.set_valign(Gtk.Align.CENTER)
        for name, rgb in COLOR_PRESETS:
            sb = Gtk.Button(label=name)
            sb.add_css_class("swatch-btn")
            sb.connect("clicked", lambda _b, c=rgb: self._apply_color_preset(c))
            swatch_box.append(sb)
        color_row.add_suffix(swatch_box)

        self.color_btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self.color_btn.set_valign(Gtk.Align.CENTER)
        self.color_btn.connect("notify::rgba", self._on_profile_meta_changed)
        color_row.add_suffix(self.color_btn)
        light_group.add(color_row)

        br_row = Adw.ActionRow(
            title="Brightness (%)",
            subtitle="Scales hardware RGB LED intensity from 0% to 100%",
        )
        self.br_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.br_scale.set_draw_value(True)
        self.br_scale.set_value_pos(Gtk.PositionType.LEFT)
        self.br_scale.set_size_request(240, -1)
        self.br_scale.set_valign(Gtk.Align.CENTER)
        self.br_scale.connect("value-changed", self._on_profile_meta_changed)
        br_row.add_suffix(self.br_scale)
        light_group.add(br_row)

        box.append(light_group)

        # 3. Profile Bank and Window Auto-Switch Group
        prof_group = Adw.PreferencesGroup(
            title="Profile Bank and Window Matching",
            description="Assign this profile to physical M1–M3 keys or auto-activate it on Hyprland windows",
        )

        slot_row = Adw.ActionRow(
            title="Hardware Bank Key (M1 – M3)",
            subtitle="Which physical M-key activates this profile",
        )
        slot_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        slot_box.add_css_class("linked")
        slot_box.set_valign(Gtk.Align.CENTER)
        self.slot_assign_btns: list[Gtk.ToggleButton] = []
        first_slot: Gtk.ToggleButton | None = None
        for idx, lbl in enumerate(["M1", "M2", "M3", "None"]):
            tb = Gtk.ToggleButton(label=lbl)
            if first_slot is not None:
                tb.set_group(first_slot)
            else:
                first_slot = tb
            slot_val = idx if idx < 3 else None
            tb.connect("toggled", self._on_slot_assign_toggled, slot_val)
            slot_box.append(tb)
            self.slot_assign_btns.append(tb)
        slot_row.add_suffix(slot_box)
        prof_group.add(slot_row)

        self.default_prof_row = Adw.SwitchRow(
            title="Use as Default Startup Profile",
            subtitle="Activate this profile when g13ctld starts",
        )
        self.default_prof_row.connect("notify::active", self._on_default_prof_toggled)
        prof_group.add(self.default_prof_row)

        match_row = Adw.ActionRow(
            title="Hyprland Window Regex (comma-separated)",
            subtitle="Automatically switch to this profile when focused window class/title matches",
        )
        self.match_entry = Gtk.Entry(placeholder_text="e.g. steam_app_.*, cs2, blender")
        self.match_entry.set_valign(Gtk.Align.CENTER)
        self.match_entry.set_size_request(260, -1)
        self.match_entry.connect("changed", self._on_profile_meta_changed)
        match_row.add_suffix(self.match_entry)
        prof_group.add(match_row)

        new_prof_row = Adw.ActionRow(
            title="Manage Profiles",
            subtitle="Clone the current profile or delete it",
        )
        self.new_prof_entry = Gtk.Entry(placeholder_text="New profile name…")
        self.new_prof_entry.set_valign(Gtk.Align.CENTER)
        self.new_prof_entry.connect("activate", self._on_add_profile)
        new_prof_row.add_suffix(self.new_prof_entry)

        add_btn = Gtk.Button(label="+ Clone")
        add_btn.add_css_class("suggested-action")
        add_btn.set_valign(Gtk.Align.CENTER)
        add_btn.connect("clicked", self._on_add_profile)
        new_prof_row.add_suffix(add_btn)

        self.del_prof_btn = Gtk.Button(label="Delete")
        self.del_prof_btn.add_css_class("destructive-action")
        self.del_prof_btn.set_valign(Gtk.Align.CENTER)
        self.del_prof_btn.connect("clicked", self._on_delete_profile)
        new_prof_row.add_suffix(self.del_prof_btn)
        prof_group.add(new_prof_row)

        box.append(prof_group)

        self.view_stack.add_titled_with_icon(
            scroll,
            "profile",
            "Profile & Stick",
            "preferences-system-symbolic",
        )

    # ======================================================================
    # UI Synchronization
    # ======================================================================
    def _sync_profile_dropdown(self) -> None:
        self._updating_ui = True
        names = list(self.cfg.profiles.keys())
        self.profile_dd.set_model(Gtk.StringList.new(names))
        if self.current_profile_name in names:
            self.profile_dd.set_selected(names.index(self.current_profile_name))
        slots = self.cfg.slot_profiles()
        for idx, btn in enumerate(self.m_header_btns):
            slot_name = slots[idx] if idx < len(slots) else None
            btn.set_label(f"M{idx + 1}: {slot_name}" if slot_name else f"M{idx + 1}")
            btn.set_sensitive(slot_name is not None)
            if slot_name == self.current_profile_name:
                btn.add_css_class("suggested-action")
            else:
                btn.remove_css_class("suggested-action")
        self.del_prof_btn.set_sensitive(len(names) > 1)
        self._updating_ui = False

    def _load_general_into_ui(self) -> None:
        self._updating_ui = True
        scr_ids = [s for s, _ in SCREEN_META]
        if self.cfg.lcd_screen in scr_ids:
            self.def_screen_row.set_selected(scr_ids.index(self.cfg.lcd_screen))
        active_scr = self._local_screens.screen
        if active_scr in self.screen_btns:
            self.screen_btns[active_scr].set_active(True)

        rot = set(self.cfg.rotation())
        for s_id, tb in self.rot_toggles.items():
            tb.set_active(s_id in rot)

        eff_ids = [e for e, _ in EFFECT_META]
        if self.cfg.screensaver_effect in eff_ids:
            self.eff_row.set_selected(eff_ids.index(self.cfg.screensaver_effect))
        if self.cfg.prayer_city in config.PRAYER_CITIES:
            self.prayer_city_row.set_selected(config.PRAYER_CITIES.index(self.cfg.prayer_city))

        self.clk_row.set_active(self.cfg.clock_12h)
        self.inv_row.set_active(self.cfg.lcd_invert)
        self.notif_row.set_active(self.cfg.notifications.enabled)
        self.timeout_row.set_value(self.cfg.notifications.timeout)
        if self.ignore_apps_entry.get_text() != ", ".join(self.cfg.notifications.ignore_apps):
            self.ignore_apps_entry.set_text(", ".join(self.cfg.notifications.ignore_apps))
        self._updating_ui = False

    def _load_profile_into_ui(self, name: str) -> None:
        if name not in self.cfg.profiles:
            return
        self._updating_ui = True
        self.current_profile_name = name
        p = self.profile

        rgba = Gdk.RGBA()
        rgba.red, rgba.green, rgba.blue, rgba.alpha = (
            p.color[0] / 255.0,
            p.color[1] / 255.0,
            p.color[2] / 255.0,
            1.0,
        )
        self.color_btn.set_rgba(rgba)
        self.br_scale.set_value(p.brightness)

        if p.stick.mode in config.STICK_MODES:
            m_idx = config.STICK_MODES.index(p.stick.mode)
            self.stick_mode_row.set_selected(m_idx)
            self.quick_stick_dd.set_selected(m_idx)
        self.dz_row.set_value(p.stick.deadzone)
        self.speed_row.set_value(p.stick.speed)
        self.speed_row.set_sensitive(p.stick.mode == "mouse")

        match_txt = ", ".join(p.match)
        if self.match_entry.get_text() != match_txt:
            self.match_entry.set_text(match_txt)

        slot_idx = self.cfg.slot_of(name)
        self.slot_assign_btns[slot_idx if slot_idx is not None else 3].set_active(True)
        self.default_prof_row.set_active(self.cfg.default_profile == name)

        self.keypad.set_profile_data(
            p.keys,
            p.color,
            p.stick.deadzone,
            p.brightness,
            slot_idx,
            p.stick.mode,
        )
        self.lcd_preview.set_color(p.color, p.brightness)
        self.editor.load_key(
            self.selected_key,
            p.keys.get(self.selected_key),
            list(self.cfg.profiles),
            stick_mode=p.stick.mode,
        )
        self._updating_ui = False
        self._sync_profile_dropdown()
        self._apply_direct_hardware_leds()

    # ======================================================================
    # User Action Callbacks
    # ======================================================================
    def _on_profile_dd_changed(self, dd: Gtk.DropDown, _pspec) -> None:
        if self._updating_ui:
            return
        names = list(self.cfg.profiles.keys())
        idx = dd.get_selected()
        if 0 <= idx < len(names):
            name = names[idx]
            self._load_profile_into_ui(name)
            try:
                ipc.request("set_profile", name=name)
            except ipc.DaemonNotRunning:
                pass

    def _activate_m_slot(self, slot_idx: int) -> None:
        slots = self.cfg.slot_profiles()
        if 0 <= slot_idx < len(slots) and slots[slot_idx]:
            target = slots[slot_idx]
            assert target is not None
            self._load_profile_into_ui(target)
            try:
                ipc.request("set_profile", name=target)
            except ipc.DaemonNotRunning:
                pass
            self._toast(f"M{slot_idx + 1} → {target}")

    def _on_slot_assign_toggled(self, btn: Gtk.ToggleButton, slot_idx: int | None) -> None:
        if not btn.get_active() or self._updating_ui:
            return
        self.cfg.set_slot(self.current_profile_name, slot_idx)
        self._sync_profile_dropdown()
        self.keypad.active_m_slot = self.cfg.slot_of(self.current_profile_name)
        self.keypad.queue_draw()
        self._save_and_reload()

    def _on_default_prof_toggled(self, row: Adw.SwitchRow, _pspec) -> None:
        if self._updating_ui:
            return
        if row.get_active():
            self.cfg.default_profile = self.current_profile_name
            self._save_and_reload()
        elif self.cfg.default_profile == self.current_profile_name:
            self._updating_ui = True
            row.set_active(True)
            self._updating_ui = False

    def _on_add_profile(self, _widget) -> None:
        name = self.new_prof_entry.get_text().strip()
        if not name or name in self.cfg.profiles:
            return
        cloned = copy.deepcopy(self.profile)
        cloned.name = name
        self.cfg.profiles[name] = cloned
        self.new_prof_entry.set_text("")
        self.current_profile_name = name
        self._load_profile_into_ui(name)
        self._save_and_reload()
        self._toast(f"Created profile '{name}'")

    def _on_delete_profile(self, _btn) -> None:
        if len(self.cfg.profiles) <= 1:
            return
        old = self.current_profile_name
        self.cfg.set_slot(old, None)
        del self.cfg.profiles[old]
        self.current_profile_name = next(iter(self.cfg.profiles))
        if self.cfg.default_profile not in self.cfg.profiles:
            self.cfg.default_profile = self.current_profile_name
        self._load_profile_into_ui(self.current_profile_name)
        self._save_and_reload()
        self._toast(f"Deleted profile '{old}'")

    def _on_quick_stick_changed(self, dd: Gtk.DropDown, _pspec) -> None:
        if self._updating_ui:
            return
        self.stick_mode_row.set_selected(dd.get_selected())

    def _on_screen_btn_toggled(self, btn: Gtk.ToggleButton, screen: str) -> None:
        if not btn.get_active() or self._updating_ui:
            return
        self._switch_lcd_screen(screen)

    def _on_deck_lcd_clicked(self) -> None:
        self._send_nav("down")

    def _send_nav(self, ev: str) -> None:
        effect = self._local_screens.navigate(ev)
        if effect and effect[0] == "profile":
            self._load_profile_into_ui(effect[1])
        self._sync_active_screen_btn(self._local_screens.screen)
        try:
            res = ipc.request("nav", event=ev)
            if res.get("screen"):
                self._sync_active_screen_btn(str(res["screen"]))
        except ipc.DaemonNotRunning:
            pass

    def _sync_active_screen_btn(self, screen: str) -> None:
        self._local_screens.screen = screen
        if screen in self.screen_btns:
            self._updating_ui = True
            self.screen_btns[screen].set_active(True)
            self._updating_ui = False

    def _switch_lcd_screen(self, screen: str) -> None:
        self._local_screens.set_screen(screen)
        self._sync_active_screen_btn(self._local_screens.screen)
        try:
            ipc.request("set_screen", screen=screen)
        except ipc.DaemonNotRunning:
            pass

    def _on_rotation_toggled(self, _btn: Gtk.ToggleButton) -> None:
        if self._updating_ui:
            return
        selected = [s_id for s_id, _ in SCREEN_META if self.rot_toggles[s_id].get_active()]
        if not selected:
            # Always keep at least one screen in rotation
            self._updating_ui = True
            _btn.set_active(True)
            self._updating_ui = False
            return
        self.cfg.screens = selected
        self._local_screens.rotation = self.cfg.rotation()
        self._save_and_reload()

    def _on_effect_row_changed(self, row: Adw.ComboRow, _pspec) -> None:
        if self._updating_ui:
            return
        eff = EFFECT_META[row.get_selected()][0]
        self.cfg.screensaver_effect = eff
        self._local_screens.screensaver_effect = eff
        self._local_screens.set_screen("screensaver")
        self._sync_active_screen_btn("screensaver")
        config.save(self.cfg)
        try:
            ipc.request("set_screensaver_effect", effect=eff, activate=True, save=True)
        except ipc.DaemonNotRunning:
            pass

    def _on_general_changed(self, *_args) -> None:
        if self._updating_ui:
            return
        self.cfg.lcd_screen = SCREEN_META[self.def_screen_row.get_selected()][0]
        self.cfg.clock_12h = self.clk_row.get_active()
        self.cfg.lcd_invert = self.inv_row.get_active()
        self.cfg.notifications.enabled = self.notif_row.get_active()
        self.cfg.notifications.timeout = int(self.timeout_row.get_value())
        self.cfg.notifications.ignore_apps = [
            a.strip() for a in self.ignore_apps_entry.get_text().split(",") if a.strip()
        ]

        self._local_screens.clock_12h = self.cfg.clock_12h
        self._local_screens.notif_timeout = float(self.cfg.notifications.timeout)
        self._save_and_reload()

    def _apply_color_preset(self, rgb: tuple[int, int, int]) -> None:
        rgba = Gdk.RGBA()
        rgba.red, rgba.green, rgba.blue, rgba.alpha = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0, 1.0
        self.color_btn.set_rgba(rgba)

    def _on_profile_meta_changed(self, *_args) -> None:
        if self._updating_ui:
            return
        p = self.profile
        c = self.color_btn.get_rgba()
        p.color = (round(c.red * 255), round(c.green * 255), round(c.blue * 255))
        p.brightness = int(self.br_scale.get_value())

        m_idx = self.stick_mode_row.get_selected()
        p.stick.mode = config.STICK_MODES[m_idx]
        p.stick.deadzone = int(self.dz_row.get_value())
        p.stick.speed = round(float(self.speed_row.get_value()), 2)
        self.speed_row.set_sensitive(p.stick.mode == "mouse")
        p.match = [m.strip() for m in self.match_entry.get_text().split(",") if m.strip()]

        self._updating_ui = True
        self.quick_stick_dd.set_selected(m_idx)
        self._updating_ui = False

        slot_idx = self.cfg.slot_of(self.current_profile_name)
        self.keypad.set_profile_data(
            p.keys,
            p.color,
            p.stick.deadzone,
            p.brightness,
            slot_idx,
            p.stick.mode,
        )
        self.lcd_preview.set_color(p.color, p.brightness)
        self.editor.load_key(
            self.selected_key,
            p.keys.get(self.selected_key),
            list(self.cfg.profiles),
            stick_mode=p.stick.mode,
        )
        self._apply_direct_hardware_leds()
        self._save_and_reload()

    def _on_key_selected(self, key: str) -> None:
        self.selected_key = key
        self.editor.load_key(
            key,
            self.profile.keys.get(key),
            list(self.cfg.profiles),
            stick_mode=self.profile.stick.mode,
        )

    def _on_key_quick_cleared(self, key: str) -> None:
        self.profile.keys.pop(key, None)
        self.editor.load_key(key, None, list(self.cfg.profiles), stick_mode=self.profile.stick.mode)
        slot_idx = self.cfg.slot_of(self.current_profile_name)
        self.keypad.set_profile_data(
            self.profile.keys,
            self.profile.color,
            self.profile.stick.deadzone,
            self.profile.brightness,
            slot_idx,
            self.profile.stick.mode,
        )
        self._save_and_reload()
        self._toast(f"Cleared {key}")

    def _on_binding_applied(self, key: str, spec: dict | None) -> None:
        if spec is None:
            self.profile.keys.pop(key, None)
        else:
            self.profile.keys[key] = spec
        slot_idx = self.cfg.slot_of(self.current_profile_name)
        self.keypad.set_profile_data(
            self.profile.keys,
            self.profile.color,
            self.profile.stick.deadzone,
            self.profile.brightness,
            slot_idx,
            self.profile.stick.mode,
        )
        self._save_and_reload()

    def _send_test_notification(
        self,
        app: str,
        summary: str,
        body: str,
        urgency: int = 1,
        progress: int | None = None,
    ) -> None:
        self._local_screens.push_notification(
            Notification(app=app, summary=summary, body=body, urgency=urgency, progress=progress)
        )
        try:
            ipc.request("notify", app=app, summary=summary, body=body, urgency=urgency, progress=progress)
        except ipc.DaemonNotRunning:
            pass

    def _dismiss_notifications(self) -> None:
        self._local_screens.clear_notifications()
        try:
            ipc.request("clear_notifications")
        except ipc.DaemonNotRunning:
            pass

    def _pomodoro_cmd(self, action: str) -> None:
        self._local_screens.set_screen("pomodoro")
        self._local_screens.pomodoro_action(action)
        self._sync_active_screen_btn("pomodoro")
        try:
            ipc.request("pomodoro", action=action, activate=True)
        except ipc.DaemonNotRunning:
            pass

    def _on_prayer_city_changed(self, _row, _pspec) -> None:
        if self._updating_ui:
            return
        idx = self.prayer_city_row.get_selected()
        if idx < len(config.PRAYER_CITIES):
            city = config.PRAYER_CITIES[idx]
            self.cfg.prayer_city = city
            self._local_screens.prayers.set_city(city)
            config.save(self.cfg)
            try:
                ipc.request("prayers", action="status", city=city, activate=True, save=True)
                self._sync_active_screen_btn("prayers")
            except ipc.DaemonNotRunning:
                self._local_screens.set_screen("prayers")
                self._sync_active_screen_btn("prayers")

    def _save_and_reload(self) -> None:
        try:
            config.save(self.cfg)
        except config.ConfigError as e:
            self._toast(f"Invalid setting: {e}")
            return
        try:
            ipc.request("reload", quiet=True)
        except ipc.DaemonNotRunning:
            pass

    def _on_start_daemon(self, _btn) -> None:
        res = subprocess.run(["systemctl", "--user", "restart", "g13ctld.service"], capture_output=True)
        if res.returncode != 0:
            subprocess.Popen(["g13ctld"], start_new_session=True)
        self._toast("Restarting g13ctld service…")

    def _toast(self, msg: str) -> None:
        t = Adw.Toast.new(msg)
        t.set_timeout(2)
        self.toast_overlay.add_toast(t)

    # ======================================================================
    # Direct Hardware Fallback & Live IPC
    # ======================================================================
    def _apply_direct_hardware_leds(self) -> None:
        if self.daemon_online:
            return
        dev = find_g13()
        if not dev:
            return
        p = self.profile
        leds = LEDs(dev.leds, dev.hidraw)
        leds.brightness = p.brightness
        leds.set_color(p.color)
        slot_idx = self.cfg.slot_of(self.current_profile_name)
        leds.set_m(slot_idx)

    def _local_lcd_tick(self) -> bool:
        if not self.daemon_online:
            now = time.monotonic()
            if self.profile.stick.mode == "lcd":
                ev = self._local_nav.update(self._direct_stick_xy[0], self._direct_stick_xy[1], now)
                if ev:
                    eff = self._local_screens.navigate(ev, now=now)
                    if eff and eff[0] == "profile":
                        self._load_profile_into_ui(eff[1])
                    self._sync_active_screen_btn(self._local_screens.screen)
            self._local_screens.tick(now)
            if self._local_screens.screen == "media" and now - self._last_media_sample >= 2.0:
                self._local_screens.media = media.now_playing_sync()
                self._last_media_sample = now
            if now - self._last_stats_sample >= 1.0:
                self._local_screens.stats = self._local_stats.sample()
                self._last_stats_sample = now

            slots = self.cfg.slot_profiles()
            slot = self.cfg.slot_of(self.current_profile_name)
            self._local_screens.profile = ProfileInfo(
                name=self.current_profile_name,
                slot=slot,
                slots=slots,
                stick_mode=self.profile.stick.mode,
            )
            c = self._local_screens.render(now=now)
            if self.cfg.lcd_invert:
                c.invert(0, 0, c.w, c.h)
            self.lcd_preview.set_canvas(c)
            self.keypad.set_lcd_canvas(c)

            try:
                if self._direct_lcd is None:
                    dev = find_g13()
                    if dev and dev.hidraw:
                        self._direct_lcd = LCD(dev.hidraw)
                        self._apply_direct_hardware_leds()
                if self._direct_lcd is not None:
                    self._direct_lcd.show(c)
            except OSError:
                if self._direct_lcd is not None:
                    self._direct_lcd.close()
                    self._direct_lcd = None
        return True

    def _set_online(self, online: bool, hw: bool = False) -> None:
        self.daemon_online = online
        if online and self._direct_lcd is not None:
            self._direct_lcd.close()
            self._direct_lcd = None

        if online:
            self.status_btn.set_label("● Connected" if hw else "● Daemon Online (No G13)")
            self.status_btn.remove_css_class("status-offline")
            self.status_btn.add_css_class("status-online")
        else:
            dev = find_g13()
            if dev and dev.hidraw:
                self.status_btn.set_label("● Direct USB (Start Daemon)")
            else:
                self.status_btn.set_label("○ Offline (Start Daemon)")
            self.status_btn.remove_css_class("status-online")
            self.status_btn.add_css_class("status-offline")

    def _on_ipc_event(self, ev: dict) -> bool:
        t = ev.get("event")
        if t == "key":
            k = ev["key"]
            down = ev["pressed"]
            self.keypad.set_key_pressed(k, down)
            if down and self.follow_toggle.get_active() and k in K.BINDABLE:
                self.keypad.select_key(k)
                self._on_key_selected(k)
        elif t == "stick":
            self.keypad.set_stick(ev["x"], ev["y"])
        elif t == "lcd":
            c = Canvas.from_bits(base64.b64decode(ev["bits"]))
            self.lcd_preview.set_canvas(c)
            self.keypad.set_lcd_canvas(c)
        elif t == "screen":
            self._sync_active_screen_btn(str(ev["screen"]))
        elif t == "profile":
            name = ev["profile"]
            if name in self.cfg.profiles and name != self.current_profile_name:
                self._load_profile_into_ui(name)
        elif t == "macro_saved":
            self.cfg = config.load()
            self._load_profile_into_ui(self.current_profile_name)
        elif t == "device":
            self._set_online(True, hw=bool(ev.get("connected")))
        return False

    def _ipc_worker(self) -> None:
        while not self._stop_ipc:
            try:
                status = ipc.request("status")
                frame = ipc.request("lcd_frame")
                GLib.idle_add(self._set_online, True, bool(status.get("connected")))
                if status.get("screen"):
                    GLib.idle_add(self._sync_active_screen_btn, str(status["screen"]))
                if frame.get("bits"):
                    GLib.idle_add(self._on_ipc_event, {"event": "lcd", "bits": frame["bits"]})
                with ipc.Client() as client:
                    for ev in client.events():
                        GLib.idle_add(self._on_ipc_event, ev)
            except Exception:
                GLib.idle_add(self._set_online, False, False)
                time.sleep(2.0)

    def _direct_evdev_worker(self) -> None:
        """Fallback reader for physical G13 stick & keys when g13ctld is not running."""
        import select
        import evdev

        while not self._stop_ipc:
            if self.daemon_online:
                time.sleep(1.0)
                continue
            dev = find_g13()
            if not dev or not dev.keys_event:
                time.sleep(1.5)
                continue
            devs = []
            try:
                devs.append(evdev.InputDevice(dev.keys_event))
                if dev.stick_event:
                    devs.append(evdev.InputDevice(dev.stick_event))
                while not self._stop_ipc and not self.daemon_online:
                    r, _, _ = select.select(devs, [], [], 0.2)
                    for d in r:
                        for ev in d.read():
                            if ev.type == 0x01 and ev.value in (0, 1):
                                name = K.G13_CODE_TO_NAME.get(ev.code)
                                if name:
                                    GLib.idle_add(
                                        self._on_ipc_event,
                                        {"event": "key", "key": name, "pressed": bool(ev.value)},
                                    )
                                    if (
                                        ev.value == 1
                                        and name == "STICK_PRESS"
                                        and self.profile.stick.mode == "lcd"
                                    ):
                                        GLib.idle_add(self._send_nav, "click")
                            elif ev.type == 0x03 and ev.code in (0, 1):
                                val = max(-1.0, min(1.0, (ev.value - 127.5) / 127.5))
                                self._direct_stick_xy[ev.code] = val
                                sx, sy = self._direct_stick_xy[0], self._direct_stick_xy[1]
                                GLib.idle_add(
                                    self._on_ipc_event,
                                    {"event": "stick", "x": round(sx, 3), "y": round(sy, 3)},
                                )
            except Exception:
                time.sleep(1.5)
            finally:
                for d in devs:
                    try:
                        d.close()
                    except Exception:
                        pass
