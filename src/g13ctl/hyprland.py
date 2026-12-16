"""Follow the focused Hyprland window via the event socket (socket2)."""

from __future__ import annotations

import asyncio
import glob
import logging
import os
import re
from typing import Callable

log = logging.getLogger(__name__)


def socket_path() -> str | None:
    rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig:
        p = os.path.join(rt, "hypr", sig, ".socket2.sock")
        if os.path.exists(p):
            return p
    # running under systemd --user the env var may be missing: pick newest instance
    cands = glob.glob(os.path.join(rt, "hypr", "*", ".socket2.sock"))
    return max(cands, key=os.path.getmtime) if cands else None


def parse_event(line: str) -> tuple[str, str] | None:
    """'activewindow>>kitty,~/src' -> ('kitty', '~/src')."""
    name, sep, data = line.partition(">>")
    if not sep or name != "activewindow":
        return None
    cls, _, title = data.partition(",")
    return cls, title


def match_profile(profiles: dict[str, list[str]], cls: str, title: str) -> str | None:
    """First profile whose ``match`` regex fully matches the class (or 'title:<re>')."""
    for name, patterns in profiles.items():
        for pat in patterns:
            try:
                if pat.startswith("title:"):
                    if re.search(pat[6:], title):
                        return name
                elif re.fullmatch(pat, cls):
                    return name
            except re.error:
                continue
    return None


class HyprlandWatcher:
    def __init__(self, on_focus: Callable[[str, str], None]):
        self.on_focus = on_focus

    async def run(self) -> None:
        while True:
            path = socket_path()
            if not path:
                await asyncio.sleep(5)
                continue
            try:
                reader, writer = await asyncio.open_unix_connection(path)
                log.info("connected to hyprland events")
                async for raw in reader:
                    ev = parse_event(raw.decode(errors="replace").rstrip("\n"))
                    if ev:
                        self.on_focus(*ev)
                writer.close()
            except asyncio.CancelledError:
                raise
            except OSError as e:
                log.debug("hyprland socket: %s", e)
            await asyncio.sleep(2)
