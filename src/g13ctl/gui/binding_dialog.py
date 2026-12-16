"""Modern Key Inspector & Binding Editor panel for GTK4 / libadwaita."""

from __future__ import annotations

import subprocess
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gdk, Gtk  # noqa: E402

from .. import actions, config, keys as K  # noqa: E402

MODE_TABS = [
    ("key", "Key"),
    ("cmd", "Cmd"),
    ("text", "Text"),
    ("macro", "Macro"),
    ("profile", "Profile"),
    ("lcd", "LCD"),
]

_GDK_KEY_MAP = {
    "Return": "enter",
    "Escape": "esc",
    "BackSpace": "backspace",
    "Tab": "tab",
    "ISO_Left_Tab": "tab",
    "space": "space",
    "Delete": "delete",
    "Insert": "insert",
    "Home": "home",
    "End": "end",
    "Page_Up": "pageup",
    "Page_Down": "pagedown",
    "Up": "up",
    "Down": "down",
    "Left": "left",
    "Right": "right",
    "minus": "minus",
    "equal": "equal",
    "bracketleft": "leftbrace",
    "bracketright": "rightbrace",
    "semicolon": "semicolon",
    "apostrophe": "apostrophe",
    "grave": "grave",
    "backslash": "backslash",
    "comma": "comma",
    "period": "dot",
    "slash": "slash",
    "Print": "print",
    "AudioPlay": "playpause",
    "AudioLowerVolume": "volumedown",
    "AudioRaiseVolume": "volumeup",
    "AudioMute": "mute",
    "AudioNext": "nextsong",
    "AudioPrev": "previoussong",
}

KEY_PRESETS_MOUSE = [
    ("Left Click", "mouse_left"),
    ("Right Click", "mouse_right"),
    ("Middle Click", "mouse_middle"),
    ("Mouse Back", "mouse_back"),
    ("Mouse Fwd", "mouse_forward"),
]

KEY_PRESETS_GAMING = [
    ("W", "w"),
    ("A", "a"),
    ("S", "s"),
    ("D", "d"),
    ("Space", "space"),
    ("Shift", "shift"),
    ("Ctrl", "ctrl"),
    ("Alt", "alt"),
    ("Tab", "tab"),
    ("E", "e"),
    ("R", "r"),
    ("F", "f"),
    ("Q", "q"),
    ("Esc", "esc"),
    ("Enter", "enter"),
]

KEY_PRESETS_MEDIA = [
    ("Play/Pause", "playpause"),
    ("Vol +", "volumeup"),
    ("Vol −", "volumedown"),
    ("Mute", "mute"),
    ("Next Track", "nextsong"),
    ("Prev Track", "previoussong"),
    ("Copy", "ctrl+c"),
    ("Paste", "ctrl+v"),
    ("Undo", "ctrl+z"),
    ("Super", "super"),
]

CMD_PRESETS = [
    ("Browser", "omarchy-launch-browser"),
    ("Terminal", "uwsm-app -- xdg-terminal-exec"),
    ("App Launcher", "omarchy-launch-walker"),
    ("Activity / btop", "omarchy-launch-or-focus-tui btop"),
    ("Workspace 1", "hyprctl dispatch workspace 1"),
    ("Workspace 2", "hyprctl dispatch workspace 2"),
    ("Workspace 3", "hyprctl dispatch workspace 3"),
    ("Toggle Float", "hyprctl dispatch togglefloating"),
    ("Fullscreen", "hyprctl dispatch fullscreen 1"),
    ("Samurai Anim", "g13ctl screensaver samurai"),
]


def _key_zone_subtitle(key: str) -> str:
    if key.startswith("L"):
        return "Under-LCD Function Button"
    if key.startswith("STICK_"):
        return "Right Thumbstick Cluster"
    if key.startswith("G"):
        idx = int(key[1:])
        if idx <= 7:
            return "Top Matrix Row (G1–G7)"
        if idx <= 14:
            return "Home Matrix Row (G8–G14)"
        if idx <= 19:
            return "Lower Matrix Row (G15–G19)"
        return "Bottom Thumb/Pinky Row (G20–G22)"
    return "Hardware Key"


def gdk_event_to_combo(keyval: int, state: Gdk.ModifierType) -> str | None:
    name = Gdk.keyval_name(keyval)
    if not name or name in (
        "Shift_L", "Shift_R", "Control_L", "Control_R",
        "Alt_L", "Alt_R", "Super_L", "Super_R", "Meta_L", "Meta_R",
    ):
        return None
    mods: list[str] = []
    if state & Gdk.ModifierType.CONTROL_MASK:
        mods.append("ctrl")
    if state & Gdk.ModifierType.SHIFT_MASK:
        mods.append("shift")
    if state & Gdk.ModifierType.ALT_MASK:
        mods.append("alt")
    if state & Gdk.ModifierType.SUPER_MASK:
        mods.append("super")

    mapped = _GDK_KEY_MAP.get(name, name.lower())
    try:
        K.key_code(mapped)
    except K.KeyNameError:
        return None
    return "+".join(mods + [mapped])


class BindingEditor(Gtk.Box):
    """Side-panel inspector for editing a single G13 key binding."""

    def __init__(self, on_apply: Callable[[str, dict | None], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.on_apply = on_apply
        self.current_key = "G1"
        self.current_mode = "key"
        self.profiles: list[str] = ["default"]
        self.steps: list[list] = []
        self._capturing = False
        self._updating = False

        # -- 1. Key Inspector Header Card -----------------------------------
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hdr.add_css_class("inspector-header")

        self.key_badge = Gtk.Label(label="G1")
        self.key_badge.add_css_class("key-hero-badge")
        hdr.append(self.key_badge)

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_col.set_hexpand(True)
        title_col.set_valign(Gtk.Align.CENTER)
        self.zone_label = Gtk.Label(label="Top Matrix Row (G1–G7)", xalign=0)
        self.zone_label.add_css_class("dim-label")
        self.zone_label.add_css_class("caption")
        self.cur_summary_label = Gtk.Label(label="Currently: Unbound", xalign=0)
        self.cur_summary_label.add_css_class("heading")
        title_col.append(self.cur_summary_label)
        title_col.append(self.zone_label)
        hdr.append(title_col)

        self.clear_btn = Gtk.Button(label="Unbind")
        self.clear_btn.add_css_class("destructive-action")
        self.clear_btn.set_valign(Gtk.Align.CENTER)
        self.clear_btn.connect("clicked", self._on_unbind_clicked)
        hdr.append(self.clear_btn)

        self.apply_btn = Gtk.Button(label="Save")
        self.apply_btn.add_css_class("suggested-action")
        self.apply_btn.set_valign(Gtk.Align.CENTER)
        self.apply_btn.connect("clicked", self._on_apply_clicked)
        hdr.append(self.apply_btn)

        self.append(hdr)

        self.nav_notice = Gtk.Label(
            label="In LCD Navigation mode, clicking the stick acts as LCD Select. Switch Stick Mode in 'Profile & Stick' to use a custom key binding here.",
            xalign=0,
            wrap=True,
        )
        self.nav_notice.add_css_class("dim-label")
        self.nav_notice.add_css_class("caption")
        self.nav_notice.set_visible(False)
        self.append(self.nav_notice)

        # -- 2. Segmented Mode Switcher Bar ---------------------------------
        mode_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        mode_bar.add_css_class("linked")
        self.mode_btns: dict[str, Gtk.ToggleButton] = {}
        first_btn: Gtk.ToggleButton | None = None
        for m_id, m_label in MODE_TABS:
            b = Gtk.ToggleButton(label=m_label)
            b.set_hexpand(True)
            if first_btn is not None:
                b.set_group(first_btn)
            else:
                first_btn = b
            b.connect("toggled", self._on_mode_btn_toggled, m_id)
            mode_bar.append(b)
            self.mode_btns[m_id] = b
        self.append(mode_bar)

        self.status_label = Gtk.Label(label="", xalign=0)
        self.status_label.add_css_class("caption")
        self.status_label.set_visible(False)
        self.append(self.status_label)

        # -- 3. Stack of Mode Editors ---------------------------------------
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)
        self.stack.set_vexpand(True)
        self.append(self.stack)

        self._build_key_page()
        self._build_cmd_page()
        self._build_text_page()
        self._build_macro_page()
        self._build_profile_page()
        self._build_lcd_page()

        # Key capture controller
        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self._on_key_captured)
        self.add_controller(key_ctrl)

    # -- Page Builders ------------------------------------------------------
    def _build_key_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.combo_entry = Gtk.Entry(placeholder_text="e.g. ctrl+shift+t, super+1, mouse_left")
        self.combo_entry.set_hexpand(True)
        self.combo_entry.connect("activate", self._on_apply_clicked)
        row.append(self.combo_entry)

        self.capture_btn = Gtk.ToggleButton(label="🎙 Record Key")
        self.capture_btn.connect("toggled", self._on_capture_toggled)
        row.append(self.capture_btn)
        page.append(row)

        page.append(self._make_preset_section("Mouse Buttons (click to bind)", KEY_PRESETS_MOUSE, self._apply_quick_key))
        page.append(self._make_preset_section("Gaming & Movement Keys", KEY_PRESETS_GAMING, self._apply_quick_key))
        page.append(self._make_preset_section("Media & Desktop Shortcuts", KEY_PRESETS_MEDIA, self._apply_quick_key))

        self.stack.add_named(page, "key")

    def _build_cmd_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.cmd_entry = Gtk.Entry(placeholder_text="Shell command, e.g. omarchy-launch-browser")
        self.cmd_entry.set_hexpand(True)
        self.cmd_entry.connect("activate", self._on_apply_clicked)
        row.append(self.cmd_entry)

        test_btn = Gtk.Button(label="▶ Test")
        test_btn.set_tooltip_text("Run this command right now to test it")
        test_btn.connect("clicked", self._on_test_cmd)
        row.append(test_btn)
        page.append(row)

        page.append(
            self._make_preset_section(
                "Omarchy & Hyprland Quick Actions (click to bind)",
                CMD_PRESETS,
                self._apply_quick_cmd,
            )
        )
        self.stack.add_named(page, "cmd")

    def _build_text_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        lbl = Gtk.Label(
            label="Types an ASCII string automatically using US keyboard layout keystrokes:",
            xalign=0,
            wrap=True,
        )
        lbl.add_css_class("dim-label")
        page.append(lbl)

        self.text_entry = Gtk.Entry(placeholder_text="Text to type when pressed…")
        self.text_entry.set_hexpand(True)
        self.text_entry.connect("activate", self._on_apply_clicked)
        page.append(self.text_entry)
        self.stack.add_named(page, "text")

    def _build_macro_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        rrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        rrow.append(Gtk.Label(label="Playback Mode:", xalign=0, hexpand=True))
        self.repeat_combo = Gtk.DropDown.new_from_strings(config.MACRO_REPEAT)
        rrow.append(self.repeat_combo)

        clear_all_btn = Gtk.Button(label="Clear All")
        clear_all_btn.connect("clicked", self._on_clear_steps)
        rrow.append(clear_all_btn)
        page.append(rrow)

        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.step_op = Gtk.DropDown.new_from_strings(config.MACRO_OPS)
        add_row.append(self.step_op)
        self.step_arg = Gtk.Entry(placeholder_text="key (w), delay ms (50), or text")
        self.step_arg.set_hexpand(True)
        self.step_arg.connect("activate", self._on_add_step)
        add_row.append(self.step_arg)

        add_btn = Gtk.Button(label="+ Add")
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", self._on_add_step)
        add_row.append(add_btn)
        page.append(add_row)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_min_content_height(130)
        self.steps_listbox = Gtk.ListBox()
        self.steps_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.steps_listbox.add_css_class("boxed-list")
        sc.set_child(self.steps_listbox)
        page.append(sc)

        hint = Gtk.Label(
            label="Tip: Press MR on the physical G13, then a G-key, type keys, and press MR again to hardware-record.",
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        page.append(hint)

        self.stack.add_named(page, "macro")

    def _build_profile_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.append(Gtk.Label(label="Target Profile:", xalign=0))
        self.prof_entry = Gtk.Entry(placeholder_text="next or profile name")
        self.prof_entry.set_hexpand(True)
        self.prof_entry.connect("activate", self._on_apply_clicked)
        row.append(self.prof_entry)
        page.append(row)

        self.prof_flow = Gtk.FlowBox()
        self.prof_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.prof_flow.set_max_children_per_line(4)
        self.prof_flow.set_row_spacing(6)
        self.prof_flow.set_column_spacing(6)
        page.append(self.prof_flow)
        self.stack.add_named(page, "profile")

    def _build_lcd_page(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.lcd_screens = ["next", "prev", "dismiss"] + list(config.SCREENS)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.append(Gtk.Label(label="LCD Action:", xalign=0, hexpand=True))
        self.lcd_combo = Gtk.DropDown.new_from_strings(self.lcd_screens)
        row.append(self.lcd_combo)
        page.append(row)

        lcd_presets = [
            ("Next Screen", "next"),
            ("Prev Screen", "prev"),
            ("Dismiss Alert", "dismiss"),
            ("System Stats", "stats"),
            ("Big Clock", "clock"),
            ("Now Playing", "media"),
            ("Profile HUD", "profile"),
            ("Pomodoro", "pomodoro"),
            ("Prayer Times", "prayers"),
            ("Screensaver", "screensaver"),
        ]
        page.append(self._make_preset_section("Quick Bind LCD Action", lcd_presets, self._apply_quick_lcd))
        self.stack.add_named(page, "lcd")

    def _make_preset_section(
        self,
        title: str,
        items: list[tuple[str, str]],
        callback: Callable[[str], None],
    ) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        lbl = Gtk.Label(label=title, xalign=0)
        lbl.add_css_class("dim-label")
        lbl.add_css_class("caption")
        box.append(lbl)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(5)
        flow.set_row_spacing(4)
        flow.set_column_spacing(4)
        for text, val in items:
            b = Gtk.Button(label=text)
            b.add_css_class("preset-chip")
            b.set_tooltip_text(val)
            b.connect("clicked", lambda _b, v=val: callback(v))
            flow.append(b)
        box.append(flow)
        return box

    # -- Quick Preset Callbacks ---------------------------------------------
    def _apply_quick_key(self, combo: str) -> None:
        self.combo_entry.set_text(combo)
        self.current_mode = "key"
        self._on_apply_clicked(None)

    def _apply_quick_cmd(self, cmd: str) -> None:
        self.cmd_entry.set_text(cmd)
        self.current_mode = "cmd"
        self._on_apply_clicked(None)

    def _apply_quick_lcd(self, scr: str) -> None:
        if scr in self.lcd_screens:
            self.lcd_combo.set_selected(self.lcd_screens.index(scr))
        self.current_mode = "lcd"
        self._on_apply_clicked(None)

    def _apply_quick_profile(self, pname: str) -> None:
        self.prof_entry.set_text(pname)
        self.current_mode = "profile"
        self._on_apply_clicked(None)

    # -- Public API ---------------------------------------------------------
    def load_key(
        self,
        key: str,
        spec: dict | None,
        profiles: list[str],
        stick_mode: str = "lcd",
    ) -> None:
        self._updating = True
        self.current_key = key
        self.profiles = profiles

        disp_key = key.replace("STICK_", "STK ")
        self.key_badge.set_label(disp_key)
        self.zone_label.set_label(_key_zone_subtitle(key))
        desc = actions.describe(spec)
        nav_reserved = key == "STICK_PRESS" and stick_mode == "lcd"
        if nav_reserved:
            fallback = f" (fallback: {desc})" if desc else ""
            self.cur_summary_label.set_label(f"LCD Select{fallback}")
        else:
            self.cur_summary_label.set_label(f"Bound: {desc}" if desc else "Currently: Unbound")
        self.nav_notice.set_visible(nav_reserved)
        self.status_label.set_visible(False)

        t = (spec or {}).get("type", "none")
        mode = t if t in self.mode_btns else "key"
        self.current_mode = mode
        self.mode_btns[mode].set_active(True)
        self.stack.set_visible_child_name(mode)

        self.combo_entry.set_text(spec.get("keys", "") if spec and t == "key" else "")
        self.text_entry.set_text(spec.get("text", "") if spec and t == "text" else "")
        self.cmd_entry.set_text(spec.get("cmd", "") if spec and t == "cmd" else "")
        self.prof_entry.set_text(spec.get("name", "next") if spec and t == "profile" else "next")
        if spec and t == "lcd" and spec.get("screen") in self.lcd_screens:
            self.lcd_combo.set_selected(self.lcd_screens.index(spec["screen"]))
        else:
            self.lcd_combo.set_selected(0)

        if spec and t == "macro":
            self.steps = [list(s) for s in spec.get("steps", [])]
            rep = spec.get("repeat", "once")
            if rep in config.MACRO_REPEAT:
                self.repeat_combo.set_selected(config.MACRO_REPEAT.index(rep))
        else:
            self.steps = []
            self.repeat_combo.set_selected(0)

        self._rebuild_profile_chips()
        self._refresh_steps_list()
        self._updating = False

    def _rebuild_profile_chips(self) -> None:
        while (child := self.prof_flow.get_first_child()) is not None:
            self.prof_flow.remove(child)
        for label, val in [("Cycle Next Profile", "next")] + [(f"Profile: {p}", p) for p in self.profiles]:
            b = Gtk.Button(label=label)
            b.add_css_class("preset-chip")
            b.connect("clicked", lambda _b, v=val: self._apply_quick_profile(v))
            self.prof_flow.append(b)

    def _refresh_steps_list(self) -> None:
        while (row := self.steps_listbox.get_row_at_index(0)) is not None:
            self.steps_listbox.remove(row)
        if not self.steps:
            empty = Gtk.Label(label="No macro steps yet — add steps above.", xalign=0)
            empty.add_css_class("dim-label")
            empty.set_margin_top(10)
            empty.set_margin_bottom(10)
            empty.set_margin_start(10)
            self.steps_listbox.append(empty)
            return

        for idx, (op, arg) in enumerate(self.steps):
            rbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            rbox.set_margin_top(4)
            rbox.set_margin_bottom(4)
            rbox.set_margin_start(8)
            rbox.set_margin_end(8)

            num = Gtk.Label(label=f"#{idx + 1}")
            num.add_css_class("dim-label")
            num.add_css_class("monospace")
            rbox.append(num)

            op_lbl = Gtk.Label(label=op.upper())
            op_lbl.add_css_class("key-badge")
            rbox.append(op_lbl)

            arg_lbl = Gtk.Label(label=f"{arg} ms" if op == "sleep" else str(arg), xalign=0, hexpand=True)
            arg_lbl.add_css_class("monospace")
            rbox.append(arg_lbl)

            rm_btn = Gtk.Button(label="✕")
            rm_btn.add_css_class("flat")
            rm_btn.connect("clicked", self._on_remove_step, idx)
            rbox.append(rm_btn)
            self.steps_listbox.append(rbox)

    # -- Event Handlers -----------------------------------------------------
    def _on_mode_btn_toggled(self, btn: Gtk.ToggleButton, mode_id: str) -> None:
        if not btn.get_active() or self._updating:
            return
        self.current_mode = mode_id
        self.stack.set_visible_child_name(mode_id)

    def _on_capture_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._capturing = btn.get_active()
        btn.set_label("Listening… Press Key" if self._capturing else "🎙 Record Key")

    def _on_key_captured(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if not self._capturing:
            return False
        combo = gdk_event_to_combo(keyval, state)
        if combo:
            self.combo_entry.set_text(combo)
            self.capture_btn.set_active(False)
            self._on_apply_clicked(None)
            return True
        return False

    def _on_test_cmd(self, _btn) -> None:
        cmd = self.cmd_entry.get_text().strip()
        if cmd:
            subprocess.Popen(["/bin/sh", "-c", cmd], start_new_session=True)

    def _on_add_step(self, _widget) -> None:
        op = config.MACRO_OPS[self.step_op.get_selected()]
        raw = self.step_arg.get_text().strip()
        arg: int | str = int(raw) if op == "sleep" and raw.isdigit() else raw
        errs = config.validate_step([op, arg])
        if errs:
            self._show_status(errs[0], error=True)
            return
        self.steps.append([op, arg])
        self.step_arg.set_text("")
        self.status_label.set_visible(False)
        self._refresh_steps_list()

    def _on_remove_step(self, _btn, idx: int) -> None:
        if 0 <= idx < len(self.steps):
            self.steps.pop(idx)
            self._refresh_steps_list()

    def _on_clear_steps(self, _btn) -> None:
        self.steps = []
        self._refresh_steps_list()

    def _on_unbind_clicked(self, _btn) -> None:
        self.cur_summary_label.set_label("Currently: Unbound")
        self._show_status(f"Unbound {self.current_key}", error=False)
        self.on_apply(self.current_key, None)

    def _on_apply_clicked(self, _widget) -> None:
        if self._updating:
            return
        t = self.current_mode
        if t == "key":
            raw_keys = self.combo_entry.get_text().strip()
            if not raw_keys:
                self._on_unbind_clicked(None)
                return
            spec = {"type": "key", "keys": raw_keys}
        elif t == "text":
            spec = {"type": "text", "text": self.text_entry.get_text()}
        elif t == "cmd":
            spec = {"type": "cmd", "cmd": self.cmd_entry.get_text().strip()}
        elif t == "macro":
            rep = config.MACRO_REPEAT[self.repeat_combo.get_selected()]
            spec = {"type": "macro", "steps": list(self.steps), "repeat": rep}
        elif t == "profile":
            spec = {"type": "profile", "name": self.prof_entry.get_text().strip()}
        elif t == "lcd":
            scr = self.lcd_screens[self.lcd_combo.get_selected()]
            spec = {"type": "lcd", "screen": scr}
        else:
            return

        errs = config.validate_binding(spec)
        if errs:
            self._show_status("Error: " + "; ".join(errs), error=True)
            return
        desc = actions.describe(spec)
        self.cur_summary_label.set_label(f"Bound: {desc}")
        self._show_status(f"Saved {self.current_key} → {desc}", error=False)
        self.on_apply(self.current_key, spec)

    def _show_status(self, msg: str, error: bool = False) -> None:
        self.status_label.set_label(msg)
        if error:
            self.status_label.remove_css_class("success")
            self.status_label.add_css_class("error")
        else:
            self.status_label.remove_css_class("error")
            self.status_label.add_css_class("success")
        self.status_label.set_visible(True)
