# g13ctl — Logitech G13 Hardware Studio, Daemon & LCD Suite for Linux

**`g13ctl`** is a complete, zero-compromise Linux driver suite for the **Logitech G13 Advanced Gameboard (`046d:c21c`)**, consisting of:
- **`g13ctld`** — An `asyncio` user-space daemon that handles key remapping (`uinput`), analog thumbstick calibration, RGB backlight & `M1`–`M3`/`MR` LEDs, on-the-fly macro recording, Hyprland window auto-switching, D-Bus notifications, MPRIS media, and the 160×43 monochrome LCD.
- **`g13ctl`** — A fast CLI for scripting profiles, LCD screens, Pomodoro sessions, screensavers, notifications, RGB colors, and hardware diagnostics (`g13ctl doctor`).
- **`g13ctl-gui`** — A dark-mode **GTK4 / libadwaita Hardware Studio** featuring an interactive, auto-scaling G13 deck visualizer, live 160×43 LCD preview, 2D analog stick monitor, preset chips, and a **Direct USB Mode** fallback that talks directly to the G13 hardware even if the background daemon is stopped.

---

## ✨ Key Highlights

### 🎹 Full 30-Key Remapping & On-Device Macro Recording
- **Bindable Keys**: `G1`–`G22`, LCD menu buttons `L1`–`L5`, and thumb cluster buttons `STICK_LEFT`, `STICK_DOWN`, `STICK_PRESS`.
- **Hardware Reserved Keys**: `M1`–`M3` switch profile banks with matching red LED indicators; `MR` records macros on the fly; `LIGHT` toggles the RGB backlight.
- **6 Action Types**:
  - `key` — Keyboard or mouse combinations (`ctrl+shift+t`, `super+1`, `mouse_left`, `playpause`), held while the physical G-key is held.
  - `text` — Type strings via `uinput`.
  - `cmd` — Launch shell commands detached (`sh -c`).
  - `macro` — Multi-step timed sequences (`tap`, `down`, `up`, `sleep`, `text`) with `once`, `while_held`, or `toggle` repeat modes.
  - `profile` — Switch to a named profile or cycle with `"next"`.
  - `lcd` — Switch LCD screen (`stats`, `clock`, `media`, `profile`, `pomodoro`, `screensaver`, `next`, `dismiss`).

### 🖥️ 160×43 Monochrome LCD Screens & Unified Joystick Navigation
By default (`stick = { mode = "lcd" }`), the thumbstick drives the LCD with **one consistent grammar across every screen** — no per-screen hijacking, and `STICK_LEFT` / `STICK_DOWN` always keep their key bindings:
- **Joystick `▲ / ▼`**: Switch to the previous / next screen in your configured rotation.
- **Joystick `◄ / ►`**: Move the highlight across the active screen's controls (holds auto-repeat).
- **`STICK_PRESS` (Click)**: Activate the highlighted control (or dismiss an active notification/toast).
- Need the stick for a game or desktop cursor instead? Set the profile's stick mode to `"mouse"`, `"wasd"`, `"arrows"`, or `"none"`.

1. **`stats` (System Telemetry)** — Real-time CPU %, CPU temperature (`k10temp` / `coretemp` / `zenpower` / thermal zones), GPU % (DRM `gpu_busy_percent`, AMD APU VRAM fallback, or `nvidia-smi`), GPU temperature, RAM usage, network RX/TX rates, and a 60-second CPU sparkline.
2. **`clock` (Big Chronometer)** — Full-screen `12×24` digital clock (`12h AM/PM` or `24h` format) with day and date.
3. **`media` (Now Playing Studio)** — Queries active media players (`Spotify`, `mpv`, `Firefox`, `VLC`, etc.) over D-Bus MPRIS2, featuring a **spinning 19×19 vinyl record disc**, **live 7-bar spectrum analyzer**, marquee or shaped Arabic/Unicode titles, playhead scrubber bar, and a **5-button dock** (`[|◄◄] [▶/❚❚] [►►|] [🔉−] [🔊+]`).
4. **`profile` (Profile & Bank HUD)** — Displays active profile name, `M1`–`M3` bank indicators (browse with `◄ / ►` and click to switch), auto-switch badge, and thumbstick mode.
5. **`pomodoro` (Interactive Pomodoro Timer)** — Hardware chronometer with radial progress ring, custom `10×17` bevelled digits, session pips (`1/4`..`4/4`), and a **4-button dock** (`[▶ START / ❚❚ PAUSE]`, `[25m]` preset cycle, `[RESET]`, `[BREAK / FOCUS]`). Continues counting down in the background even while viewing other screens.
6. **`prayers` (Islamic Prayer Times & Adhan HUD)** — Offline astronomical prayer times (`Fajr`, `Dhuhr`, `Asr`, `Maghrib`, `Isha` + `Sunrise`) with city & calculation method presets (`Cairo`, `Makkah`, `Jerusalem`, `Dubai`, `Istanbul`, `London`, `New York`), shaped Arabic prayer titles (`صلاة الفجر`), live `-HH:MM:SS` countdown pill, 5-column schedule dock (`◄ / ►` to inspect prayers, click to jump back to upcoming), and automatic Adhan notifications.
7. **`screensaver` (20 FPS Manga & Procedural Animations)** — Includes 1-bit *Vagabond* (Miyamoto Musashi) live scenes (`samurai`, `musashi_field`, `musashi_rain`, `musashi_zen`) plus procedural animations (`rain`, `scan`, `wave`, `swarm`, `bounce`, and `auto` rotation).

### 🔔 Desktop Notifications (English + Arabic RTL + OSD Progress)
- Passively monitors `org.freedesktop.Notifications` via `busctl --user monitor` without hijacking your desktop notification daemon (`mako`, `swaync`, `dunst`, `quickshell`).
- Features a slide-in framed card, pixel-art category icons (Chat, Music, Volume/OSD, Critical Alert, Bell), live clock & queue badge (`+2`), bottom timeout countdown bar, `replaces_id` in-place updates, and `value` hint progress bars.
- **Full Arabic RTL Support**: Automatically detects Arabic/RTL scripts and renders contextually shaped glyphs flush-right using `PangoCairo`.

---

## 🚀 Quick Installation (Any Linux Distro)

`g13ctl` includes an automated installer that supports **Arch Linux / Omarchy**, **Ubuntu / Debian / Pop!_OS**, **Fedora / Nobara**, and **openSUSE**.

```bash
git clone <your-repo-url> ~/Projects/g13ctl
cd ~/Projects/g13ctl
./install.sh
```

### What `./install.sh` Does:
1. **System Setup (`sudo ./scripts/setup-system.sh`)**:
   - Installs required OS packages (`python-evdev`, `GTK4`, `libadwaita`, `PyGObject`, `PangoCairo`, `Pillow`, `libnotify`).
   - Installs `/etc/udev/rules.d/70-g13ctl.rules` using `uaccess` seat ACLs (grants the logged-in user direct access to G13 `evdev`, `hidraw`, LEDs, and `/dev/uinput` **without** needing root or `input` group membership).
   - Configures `/etc/modules-load.d/uinput.conf` and loads the `uinput` kernel module.
2. **User Binaries & Desktop Integration**:
   - Installs `g13ctl`, `g13ctld`, and `g13ctl-gui` into `~/.local/bin/`.
   - Installs the application launcher (`~/.local/share/applications/g13ctl.desktop`) and vector icon (`~/.local/share/icons/hicolor/scalable/apps/g13ctl.svg`).
   - Creates a default `~/.config/g13ctl/config.toml` if none exists.
3. **Background Service**:
   - Installs, enables, and starts the systemd user unit (`~/.config/systemd/user/g13ctld.service`).
4. **Verification**:
   - Runs `g13ctl doctor` to verify all hardware nodes, permissions, and dependencies.

> **Uninstalling**: Run `./uninstall.sh` to stop the service and remove launchers (preserves `~/.config/g13ctl/config.toml`), or `./uninstall.sh --purge` to remove configuration and udev rules as well.

---

## 🛠️ CLI Reference (`g13ctl`)

```bash
# 1. Hardware & permission diagnostics
g13ctl doctor
g13ctl status
g13ctl status --json

# 2. Switch or list profiles
g13ctl profile                 # list profiles (* marks active)
g13ctl profile gaming          # switch to 'gaming'
g13ctl profile next            # cycle to next profile
g13ctl reload                  # reload ~/.config/g13ctl/config.toml

# 3. Switch or navigate LCD screens
g13ctl screen stats            # stats | clock | media | profile | pomodoro | prayers | screensaver | next | prev | dismiss
g13ctl nav down                # up | down | left | right | click (same as LCD stick navigation)

# 4. Pomodoro timer
g13ctl pomodoro toggle         # start or pause timer
g13ctl pomodoro 25m            # set preset duration (15m | 20m | 25m | 30m | 45m | 60m)
g13ctl pomodoro +5             # add 5 minutes (+1 | -1 | +5 | -5)
g13ctl pomodoro skip           # advance to next phase (Focus -> Short Break -> Long Break)
g13ctl pomodoro reset          # reset current phase timer
g13ctl pomodoro status         # print current phase and remaining time

# 5. Islamic Prayer Times & City Schedule
g13ctl prayers                 # switch to Prayer screen and print today's timetable
g13ctl prayers -c Cairo --save # set city preset (Cairo | Alexandria | Makkah | Madinah | Riyadh | Jerusalem | Dubai | Doha | Kuwait | Amman | Istanbul | London | New York)

# 6. Now Playing (MPRIS2) Media HUD & Transport
g13ctl media                   # switch to Media screen and print active track info
g13ctl media toggle            # play/pause active media player (toggle | next | prev | vol-up | vol-down)

# 7. Animated LCD screensavers
g13ctl screensaver samurai --save       # cycle all 3 Vagabond Musashi scenes
g13ctl screensaver musashi_rain --save  # single scene: musashi_field | musashi_rain | musashi_zen
g13ctl screensaver auto --save          # cycle all procedural + samurai effects

# 6. Send notifications to the G13 LCD (works with or without daemon running)
g13ctl notify "Build Complete" "All 29 unit tests passed" -a "CI"
g13ctl notify "رسالة جديدة" "مرحباً بك في لوحة التحكم G13" -a "تيليجرام"
g13ctl notify "Master Volume" "" -a "Audio" -p 75

# 7. RGB Backlight, Brightness & LCD Polarity
g13ctl color 255 8 8 --save    # set RGB color (or hex: g13ctl color "#ff0808" --save)
g13ctl brightness 80 --save    # scale backlight intensity (0..100%)
g13ctl backlight toggle        # on | off | toggle
g13ctl lcd invert toggle --save
g13ctl clock 12h --save        # 12h | 24h | toggle

# 8. Custom LCD messages, images, ASCII preview & live event monitor
g13ctl lcd text "Hello" "from g13ctl" -t 4
g13ctl lcd image path/to/logo.png -t 5
g13ctl lcd test
g13ctl lcd preview             # print live 160x43 LCD frame as ASCII art in terminal
g13ctl monitor                 # stream real-time key & thumbstick events
```

---

## ⚙️ Configuration (`~/.config/g13ctl/config.toml`)

`g13ctl` stores its configuration in clean, human-readable TOML at `~/.config/g13ctl/config.toml`:

```toml
[general]
default_profile = "default"
lcd_screen = "stats"              # startup screen: stats | clock | media | profile | pomodoro | prayers | screensaver
screens = ["stats", "clock", "media", "profile", "pomodoro", "prayers", "screensaver"]
lcd_invert = false
screensaver_effect = "samurai"    # auto | samurai | musashi_field | musashi_rain | musashi_zen | rain | scan | wave | swarm | bounce
prayer_city = "Cairo"
clock_12h = true
record_source = "g13"             # "g13" or "all_keyboards"
m_slots = ["default", "gaming", "work"]

[notifications]
enabled = true
timeout = 10
ignore_apps = ["Spotify"]

[profiles.default]
color = [255, 8, 8]
brightness = 80
stick = { mode = "lcd", deadzone = 20, speed = 1.0, accel = 1.6 }
match = []                        # Hyprland window class regexes (or "title:<regex>")

[profiles.default.keys]
G1 = { type = "key", keys = "super+1" }
G8 = { type = "key", keys = "ctrl+c" }
G9 = { type = "key", keys = "ctrl+v" }
G15 = { type = "key", keys = "super+return" }
G16 = { type = "cmd", cmd = "notify-send g13ctl 'Ready!'" }
G19 = { type = "macro", steps = [["tap", "ctrl+s"], ["sleep", 50], ["text", "saved"]], repeat = "once" }
L1 = { type = "lcd", screen = "stats" }
L2 = { type = "lcd", screen = "clock" }
L3 = { type = "lcd", screen = "pomodoro" }
L4 = { type = "lcd", screen = "screensaver" }
L5 = { type = "lcd", screen = "dismiss" }
STICK_LEFT = { type = "key", keys = "mouse_left" }
STICK_DOWN = { type = "key", keys = "mouse_right" }
STICK_PRESS = { type = "key", keys = "mouse_middle" }
```

---

## 🧪 Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## 🔧 Troubleshooting

- **`g13ctl doctor` reports `[MISS] LCD hidraw writable` or `/dev/uinput writable`**:
  Run `sudo ./scripts/setup-system.sh` (or `./install.sh`) to install `/etc/udev/rules.d/70-g13ctl.rules` and trigger `udevadm`.
- **Macro recording (`MR`) from an external keyboard**:
  By default, `record_source = "g13"` records keys from the G13 itself so no extra permissions are required on your main keyboard. To record from external keyboards, set `record_source = "all_keyboards"` in `config.toml` and add:
  ```udev
  SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_KEYBOARD}=="1", TAG+="uaccess"
  ```
- **Viewing daemon logs**:
  ```bash
  journalctl --user -u g13ctld.service -f
  ```
