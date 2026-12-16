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


def socket_path() -> Path:
    rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return Path(rt) / "g13ctl.sock"


class IPCServer:
    def __init__(self, handler: Callable[[dict], Awaitable[dict]], on_disconnect: Callable[[object], None] | None = None):
        self.handler = handler
        self.on_disconnect = on_disconnect
        self.subscribers: set[asyncio.StreamWriter] = set()
        self.server: asyncio.base_events.Server | None = None

    async def start(self, path: Path | None = None) -> None:
        path = path or socket_path()
        if path.exists():
            # refuse to steal a live daemon's socket
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(str(path))
                s.close()
                raise RuntimeError(f"another g13ctld is already running ({path})")
            except ConnectionRefusedError:
                path.unlink()
            except FileNotFoundError:
                pass
        self.server = await asyncio.start_unix_server(self._client, path=str(path))
        os.chmod(path, 0o600)
        self.path = path

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async for line in reader:
                if not line.strip():
                    continue
                try:
                    req = json.loads(line)
                    if req.get("cmd") == "subscribe":
                        self.subscribers.add(writer)
                        resp = {"ok": True}
                    else:
                        req["_conn"] = writer
                        resp = await self.handler(req)
                except Exception as e:  # report to the client, keep serving
                    log.debug("ipc error", exc_info=True)
                    resp = {"ok": False, "error": str(e)}
                writer.write((json.dumps(resp) + "\n").encode())
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.subscribers.discard(writer)
            if self.on_disconnect:
                self.on_disconnect(writer)
            writer.close()

    def publish(self, event: dict) -> None:
        data = (json.dumps(event) + "\n").encode()
        for w in list(self.subscribers):
            if w.is_closing():
                self.subscribers.discard(w)
                continue
            w.write(data)

    async def close(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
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
        try:
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(timeout)
            self.sock.connect(str(self.path))
        except (FileNotFoundError, ConnectionRefusedError) as e:
            raise DaemonNotRunning(f"g13ctld is not running ({e.strerror})") from None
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
