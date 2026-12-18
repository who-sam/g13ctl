"""Daemon <-> client IPC over a unix socket, newline-delimited JSON.

Request:  {"cmd": "status", ...args}
Response: {"ok": true, ...} | {"ok": false, "error": "..."}
"subscribe" turns the connection into an event stream: {"event": "key", ...}
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from pathlib import Path
from typing import Awaitable, Callable, Iterator

log = logging.getLogger(__name__)

#: longest request line accepted (lcd_frame carries a base64 frame)
LINE_LIMIT = 1 << 20
#: a subscriber whose unsent backlog exceeds this is too slow and gets dropped
#: (otherwise a stalled GUI makes the daemon buffer 20 LCD frames/s forever)
MAX_SUBSCRIBER_BACKLOG = 1 << 20


class SocketInUse(RuntimeError):
    """Another live daemon owns the IPC socket."""


def socket_path() -> Path:
    rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return Path(rt) / "g13ctl.sock"


class IPCServer:
    def __init__(self, handler: Callable[[dict], Awaitable[dict]], on_disconnect: Callable[[object], None] | None = None):
        self.handler = handler
        self.on_disconnect = on_disconnect
        self.subscribers: set[asyncio.StreamWriter] = set()
        self.clients: set[asyncio.StreamWriter] = set()
        self.server: asyncio.base_events.Server | None = None

    @property
    def has_subscribers(self) -> bool:
        return bool(self.subscribers)

    async def start(self, path: Path | None = None) -> None:
        path = path or socket_path()
        if path.exists() or path.is_symlink():
            # refuse to steal a live daemon's socket; remove a stale one
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1.0)
                try:
                    s.connect(str(path))
                except (ConnectionRefusedError, FileNotFoundError, NotADirectoryError):
                    live = False
                except OSError as e:  # e.g. timeout: a hung daemon still owns it
                    raise SocketInUse(f"cannot check existing socket {path}: {e}") from None
                else:
                    live = True
            if live:
                raise SocketInUse(f"another g13ctld is already running ({path})")
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        path.parent.mkdir(parents=True, exist_ok=True)
        self.server = await asyncio.start_unix_server(self._client, path=str(path), limit=LINE_LIMIT)
        os.chmod(path, 0o600)
        self.path = path

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.clients.add(writer)
        try:
            while True:
                try:
                    line = await reader.readline()
                except ValueError:  # line longer than LINE_LIMIT: the rest is garbage
                    writer.write(b'{"ok": false, "error": "request too long"}\n')
                    await writer.drain()
                    break
                if not line:
                    break
                if not line.strip():
                    continue
                try:
                    req = json.loads(line)
                    if not isinstance(req, dict):
                        raise ValueError("request must be a JSON object")
                    if req.get("cmd") == "subscribe":
                        self.subscribers.add(writer)
                        resp = {"ok": True}
                    else:
                        req["_conn"] = writer
                        resp = await self.handler(req)
                    data = (json.dumps(resp) + "\n").encode()
                except Exception as e:  # report to the client, keep serving
                    log.debug("ipc error", exc_info=True)
                    data = (json.dumps({"ok": False, "error": str(e) or type(e).__name__}) + "\n").encode()
                writer.write(data)
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.subscribers.discard(writer)
            self.clients.discard(writer)
            if self.on_disconnect:
                try:
                    self.on_disconnect(writer)
                except Exception:
                    log.exception("ipc on_disconnect failed")
            writer.close()

    def publish(self, event: dict) -> None:
        if not self.subscribers:
            return
        data = (json.dumps(event) + "\n").encode()
        for w in list(self.subscribers):
            if w.is_closing():
                self.subscribers.discard(w)
                continue
            if w.transport.get_write_buffer_size() > MAX_SUBSCRIBER_BACKLOG:
                log.warning("dropping IPC subscriber that stopped reading events")
                self.subscribers.discard(w)
                w.transport.abort()
                continue
            w.write(data)

    async def close(self) -> None:
        if self.server:
            self.server.close()
            # since Python 3.12 wait_closed() also waits for every open client
            # connection; a connected GUI would hang shutdown, so close them first
            for w in list(self.clients):
                w.close()
            try:
                await asyncio.wait_for(self.server.wait_closed(), 2.0)
            except asyncio.TimeoutError:
                pass
        try:
            self.path.unlink()
        except (OSError, AttributeError):
            pass


# --------------------------------------------------------------------------
# synchronous client (CLI / GUI)
# --------------------------------------------------------------------------

class DaemonNotRunning(ConnectionError):
    pass


class Client:
    def __init__(self, path: Path | None = None, timeout: float = 3.0):
        self.path = path or socket_path()
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.settimeout(timeout)
            self.sock.connect(str(self.path))
        except (FileNotFoundError, ConnectionRefusedError) as e:
            self.sock.close()
            raise DaemonNotRunning(f"g13ctld is not running ({e.strerror})") from None
        except BaseException:
            self.sock.close()
            raise
        self.file = self.sock.makefile("rwb")

    def request(self, cmd: str, **args) -> dict:
        self.file.write((json.dumps({"cmd": cmd, **args}) + "\n").encode())
        self.file.flush()
        line = self.file.readline()
        if not line:
            raise DaemonNotRunning("daemon closed the connection")
        return json.loads(line)

    def events(self) -> Iterator[dict]:
        """Subscribe and yield events forever (blocking)."""
        self.sock.settimeout(None)
        self.request("subscribe")
        for line in self.file:
            if line.strip():
                yield json.loads(line)

    def close(self) -> None:
        try:
            self.file.close()
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def request(cmd: str, **args) -> dict:
    with Client() as c:
        return c.request(cmd, **args)
