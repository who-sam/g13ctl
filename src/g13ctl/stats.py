"""System statistics from /proc and /sys (no psutil needed)."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _hwmon(name: str) -> str | None:
    for d in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        if _read(os.path.join(d, "name")) == name:
            return d
    return None


@dataclass
class Snapshot:
    cpu: float = 0.0            # 0..1
    cpu_temp: float | None = None
    gpu: float | None = None    # 0..1
    gpu_temp: float | None = None
    ram: float = 0.0            # 0..1
    ram_used_gb: float = 0.0
    net_rx: float = 0.0         # bytes/s
    net_tx: float = 0.0
    cpu_hist: list[float] = field(default_factory=list)


class Stats:
    CPU_TEMP_SENSORS = ("k10temp", "coretemp", "zenpower", "cpu_thermal", "x86_pkg_temp", "acpitz", "thinkpad")
    GPU_TEMP_SENSORS = ("amdgpu", "radeon", "nouveau", "i915", "xe")

    def __init__(self, history: int = 60):
        self._prev_cpu: tuple[int, int] | None = None
        self._prev_net: tuple[float, int, int] | None = None
        self.hist: deque[float] = deque(maxlen=history)
        self.cpu_hwmon = next((h for h in map(_hwmon, self.CPU_TEMP_SENSORS) if h), None)
        self.gpu_hwmon = next((h for h in map(_hwmon, self.GPU_TEMP_SENSORS) if h), None)
        busy = sorted(glob.glob("/sys/class/drm/card*/device/gpu_busy_percent"))
        if not busy:
            busy = sorted(glob.glob("/sys/class/drm/card*/gt_busy_percent"))
        self.gpu_busy = busy[0] if busy else None
        vram = sorted(glob.glob("/sys/class/drm/card*/device/mem_info_vram_total"))
        self.gpu_dev = os.path.dirname(vram[0]) if vram else (os.path.dirname(busy[0]) if busy else None)
        self._has_nvidia_smi = bool(
            not self.gpu_busy and not self.gpu_dev and shutil.which("nvidia-smi")
        )
        self._nv_cache: tuple[float, float | None, float | None] = (0.0, None, None)

    def _cpu(self) -> float:
        lines = (_read("/proc/stat") or "").splitlines()
        try:
            vals = list(map(int, lines[0].split()[1:]))
        except (IndexError, ValueError):
            return 0.0
        if len(vals) < 4:
            return 0.0
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals[:8])
        prev = self._prev_cpu
        self._prev_cpu = (idle, total)
        if not prev or total == prev[1]:
            return 0.0
        return max(0.0, min(1.0, 1.0 - (idle - prev[0]) / (total - prev[1])))

    @staticmethod
    def _temp(hwmon: str | None, fallback_thermal: bool = False) -> float | None:
        if hwmon:
            v = _read(os.path.join(hwmon, "temp1_input"))
            if v and v.lstrip("-").isdigit():
                return int(v) / 1000.0
        if fallback_thermal:
            for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
                v = _read(tz)
                if v and v.lstrip("-").isdigit() and int(v) > 0:
                    return int(v) / 1000.0
        return None

    def _nvidia_stats(self) -> tuple[float | None, float | None]:
        if not self._has_nvidia_smi:
            return None, None
        now = time.monotonic()
        if now - self._nv_cache[0] < 2.0:
            return self._nv_cache[1], self._nv_cache[2]
        try:
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=0.5,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = [p.strip() for p in res.stdout.splitlines()[0].split(",")]
                util = max(0.0, min(1.0, float(parts[0]) / 100.0)) if parts else None
                temp = float(parts[1]) if len(parts) > 1 else None
                self._nv_cache = (now, util, temp)
                return util, temp
        except Exception:
            pass
        self._nv_cache = (now, None, None)
        return None, None

    @staticmethod
    def _mem() -> tuple[float, float]:
        info = {}
        for ln in (_read("/proc/meminfo") or "").splitlines():
            k, _, rest = ln.partition(":")
            f = rest.split()
            if f and f[0].isdigit():
                info[k] = int(f[0])
        total = info.get("MemTotal", 0) or 1
        avail = info.get("MemAvailable", total)
        used = total - avail
        return used / total, used / 1024 / 1024

    def _net(self) -> tuple[float, float]:
        rx = tx = 0
        for ln in (_read("/proc/net/dev") or "").splitlines()[2:]:
            name, _, rest = ln.partition(":")
            name = name.strip()
            if name == "lo" or name.startswith(("docker", "veth", "br-", "virbr")):
                continue
            f = rest.split()
            if len(f) < 9 or not (f[0].isdigit() and f[8].isdigit()):
                continue
            rx += int(f[0])
            tx += int(f[8])
        now = time.monotonic()
        prev = self._prev_net
        self._prev_net = (now, rx, tx)
        if not prev or now <= prev[0]:
            return 0.0, 0.0
        dt = now - prev[0]
        # an interface going away (VPN down, USB tether unplugged) shrinks the
        # totals: clamp instead of showing a negative rate on the LCD
        return max(0.0, (rx - prev[1]) / dt), max(0.0, (tx - prev[2]) / dt)

    def _gpu(self) -> float | None:
        if self.gpu_busy:
            v = _read(self.gpu_busy)
            if v and v.isdigit():
                return max(0.0, min(1.0, int(v) / 100.0))
        # Fallback for AMD APUs where gpu_busy_percent returns EOPNOTSUPP:
        # use VRAM usage (mem_info_vram_used / mem_info_vram_total)
        if self.gpu_dev:
            used = _read(os.path.join(self.gpu_dev, "mem_info_vram_used"))
            total = _read(os.path.join(self.gpu_dev, "mem_info_vram_total"))
            if used and total and used.isdigit() and total.isdigit() and int(total) > 0:
                return max(0.0, min(1.0, int(used) / int(total)))
        nv_util, _ = self._nvidia_stats()
        return nv_util

    def sample(self) -> Snapshot:
        s = Snapshot()
        s.cpu = self._cpu()
        self.hist.append(s.cpu)
        s.cpu_hist = list(self.hist)
        s.cpu_temp = self._temp(self.cpu_hwmon, fallback_thermal=True)
        s.gpu = self._gpu()
        s.gpu_temp = self._temp(self.gpu_hwmon, fallback_thermal=False)
        if s.gpu_temp is None and self._has_nvidia_smi:
            _, s.gpu_temp = self._nvidia_stats()
        s.ram, s.ram_used_gb = self._mem()
        s.net_rx, s.net_tx = self._net()
        return s


def human_rate(bps: float) -> str:
    """Compact byte rate: 512B, 1.2K, 34K, 5.6M ..."""
    for unit in "BKMG":
        if bps < 999.5 or unit == "G":
            return f"{bps:.0f}{unit}" if unit == "B" or bps >= 9.95 else f"{bps:.1f}{unit}"
        bps /= 1000.0
    return "?"
