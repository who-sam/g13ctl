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
#: the server's replies to Notify carry the id it assigned; later updates of the
#: same notification (volume OSD, download progress) reference it in replaces_id
REPLY_MATCH = "type='method_return',sender='org.freedesktop.Notifications'"
PENDING_MAX = 64
LINE_LIMIT = 32 << 20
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
    id: int = 0                  # server-assigned id (from the Notify reply), 0 = unknown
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


def _load_message(line: str) -> dict | None:
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return None
    return msg if isinstance(msg, dict) else None


def _notification_from_message(msg: dict) -> Notification | None:
    if msg.get("type") != "method_call" or msg.get("member") != "Notify":
        return None
    payload = msg.get("payload")
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or len(data) < 8:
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


def parse_monitor_line(line: str) -> Notification | None:
    """Parse one ``busctl monitor --json=short`` line into a Notification."""
    msg = _load_message(line)
    return _notification_from_message(msg) if msg else None


def notify_reply(msg: dict) -> tuple[tuple[object, object], int] | None:
    """For a Notify method_return: ((caller, call cookie), server-assigned id)."""
    if msg.get("type") != "method_return":
        return None
    payload = msg.get("payload")
    data = payload.get("data") if isinstance(payload, dict) else None
    if (not isinstance(data, list) or len(data) != 1 or isinstance(data[0], bool)
            or not isinstance(data[0], int)):
        return None
    return (msg.get("destination"), msg.get("reply_cookie")), data[0]


class NotificationWatcher:
    def __init__(self, on_notification: Callable[[Notification], None]):
        self.on_notification = on_notification
        self.proc: asyncio.subprocess.Process | None = None
        #: Notify calls awaiting their reply: (sender, cookie) -> Notification
        self._pending: dict[tuple[object, object], Notification] = {}

    def handle_line(self, line: str) -> None:
        msg = _load_message(line)
        if msg is None:
            return
        n = _notification_from_message(msg)
        if n is not None:
            key = (msg.get("sender"), msg.get("cookie"))
            if key[1] is not None:
                self._pending[key] = n
                while len(self._pending) > PENDING_MAX:
                    self._pending.pop(next(iter(self._pending)))
            self.on_notification(n)
            return
        reply = notify_reply(msg)
        if reply is not None:
            n = self._pending.pop(reply[0], None)
            if n is not None:
                n.id = reply[1]
                if not n.replaces_id:
                    # an update replaces the notification under its own id, so the
                    # copy already queued on the LCD now matches future replacements
                    n.replaces_id = reply[1]

    async def run(self) -> None:
        backoff = 1.0
        warned_missing = False
        while True:
            started = time.monotonic()
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    "busctl", "--user", "monitor", "--json=short", "--match", MATCH, "--match", REPLY_MATCH,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    stdin=asyncio.subprocess.DEVNULL,
                    # notifications may carry an image-data hint (raw pixels as a
                    # JSON number array): lines of several MB are normal
                    limit=LINE_LIMIT,
                )
                assert self.proc.stdout
                while True:
                    try:
                        raw = await self.proc.stdout.readline()
                    except ValueError:  # over LINE_LIMIT: drop that one message
                        log.debug("skipping oversized notification message")
                        continue
                    if not raw:
                        break
                    try:
                        self.handle_line(raw.decode(errors="replace"))
                    except Exception:
                        log.exception("notification handler failed")
                await self.proc.wait()
                log.debug("busctl monitor exited (%s)", self.proc.returncode)
            except asyncio.CancelledError:
                self.stop()
                raise
            except FileNotFoundError:
                if not warned_missing:
                    log.warning("busctl not found: desktop notifications will not be mirrored")
                    warned_missing = True
            except Exception:
                log.exception("notification monitor failed")
            finally:
                # never leave an orphaned monitor behind before spawning a new one
                await self._reap()
            if time.monotonic() - started > 30.0:
                backoff = 1.0  # it ran fine for a while: restart promptly
            await asyncio.sleep(backoff)
            backoff = min(30.0, backoff * 2)

    async def _reap(self) -> None:
        proc = self.proc
        if proc is None:
            return
        if proc.returncode is None:
            self.stop()
            try:
                await asyncio.wait_for(asyncio.shield(proc.wait()), 2.0)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            except asyncio.CancelledError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                raise
        self.proc = None

    def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass
