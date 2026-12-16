"""Passive desktop-notification mirror.

Runs ``busctl --user monitor`` filtered to org.freedesktop.Notifications.Notify.
This is an eavesdrop-only monitor: the real notification server (quickshell / mako)
keeps working untouched.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger(__name__)

MATCH = "interface='org.freedesktop.Notifications',member='Notify'"
_TAG = re.compile(r"<[^>]+>")


@dataclass
class Notification:
    app: str
    summary: str
    body: str
    urgency: int = 1            # 0 low, 1 normal, 2 critical
    timeout_ms: int = -1
    replaces_id: int = 0
    icon_name: str = ""
    progress: int | None = None  # 0..100 when 'value' hint is present (OSD / downloads)
    received: float = field(default_factory=time.monotonic)

    @property
    def critical(self) -> bool:
        return self.urgency >= 2


def clean(text: str) -> str:
    """Strip the small HTML subset notifications may carry; collapse whitespace."""
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    lines = [" ".join(ln.split()) for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def parse_monitor_line(line: str) -> Notification | None:
    """Parse one ``busctl monitor --json=short`` line into a Notification."""
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return None
    if msg.get("type") != "method_call" or msg.get("member") != "Notify":
        return None
    data = (msg.get("payload") or {}).get("data") or []
    if len(data) < 8:
        return None
    app, rid, icon, summary, body, _actions, hints, timeout = data[:8]
    urgency = 1
    progress: int | None = None
    if isinstance(hints, dict):
        if "urgency" in hints:
            try:
                urgency = int(hints["urgency"].get("data", 1))
            except (TypeError, ValueError, AttributeError):
                pass
        if "value" in hints:
            try:
                progress = max(0, min(100, int(hints["value"].get("data", 0))))
            except (TypeError, ValueError, AttributeError):
                pass
    return Notification(
        app=str(app) or "notification",
        summary=clean(str(summary)),
        body=clean(str(body)),
        urgency=urgency,
        timeout_ms=int(timeout) if isinstance(timeout, int) else -1,
        replaces_id=int(rid) if isinstance(rid, int) else 0,
        icon_name=str(icon or ""),
        progress=progress,
    )


class NotificationWatcher:
    def __init__(self, on_notification: Callable[[Notification], None]):
        self.on_notification = on_notification
        self.proc: asyncio.subprocess.Process | None = None

    async def run(self) -> None:
        backoff = 1.0
        while True:
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    "busctl", "--user", "monitor", "--json=short", "--match", MATCH,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    stdin=asyncio.subprocess.DEVNULL,
                    limit=1 << 20,
                )
                backoff = 1.0
                assert self.proc.stdout
                async for raw in self.proc.stdout:
                    n = parse_monitor_line(raw.decode(errors="replace"))
                    if n:
                        self.on_notification(n)
                await self.proc.wait()
            except asyncio.CancelledError:
                self.stop()
                raise
            except Exception:
                log.exception("notification monitor failed")
            await asyncio.sleep(backoff)
            backoff = min(30.0, backoff * 2)

    def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass
