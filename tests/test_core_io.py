"""IPC server robustness, notification/hyprland watchers, device discovery,
stats and small action/recorder fixes."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from g13ctl import actions, device, hyprland, ipc, keys as K, media, notifications, recorder, stats
from g13ctl.output import FakeOutput


class TestIPCServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "g13.sock"

    def tearDown(self):
        self.tmp.cleanup()

    async def _req(self, raw: bytes) -> list[dict]:
        reader, writer = await asyncio.open_unix_connection(str(self.path), limit=1 << 22)
        writer.write(raw)
        await writer.drain()
        writer.write_eof()
        out = [json.loads(ln) async for ln in reader if ln.strip()]
        writer.close()
        return out

    def test_bad_requests_get_errors_and_server_survives(self):
        async def handler(req):
            return {"ok": True, "echo": req["cmd"], "weird": object() if req["cmd"] == "obj" else 1}

        async def go():
            srv = ipc.IPCServer(handler)
            await srv.start(self.path)
            res = await self._req(b'not json\n[1, 2]\n{"cmd": "obj"}\n{"cmd": "x"}\n')
            self.assertEqual([r["ok"] for r in res], [False, False, False, True])
            res = await self._req(b'{"cmd": "' + b"a" * (ipc.LINE_LIMIT + 10) + b'"}\n')
            self.assertEqual(res[0]["ok"], False)
            res = await self._req(b'{"cmd": "y"}\n')
            self.assertEqual(res, [{"ok": True, "echo": "y", "weird": 1}])
            await srv.close()
        asyncio.run(go())

    def test_close_does_not_hang_on_connected_subscriber(self):
        async def go():
            srv = ipc.IPCServer(lambda req: None)  # type: ignore[arg-type]
            await srv.start(self.path)
            reader, writer = await asyncio.open_unix_connection(str(self.path))
            writer.write(b'{"cmd": "subscribe"}\n')
            await reader.readline()
            await asyncio.wait_for(srv.close(), 5.0)
            self.assertFalse(self.path.exists())
            writer.close()
        asyncio.run(go())

    def test_stalled_subscriber_is_dropped(self):
        async def go():
            srv = ipc.IPCServer(lambda req: None)  # type: ignore[arg-type]
            await srv.start(self.path)
            s = socket.socket(socket.AF_UNIX)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            s.connect(str(self.path))
            s.sendall(b'{"cmd": "subscribe"}\n')
            for _ in range(100):
                await asyncio.sleep(0.01)
                if srv.subscribers:
                    break
            big = {"event": "lcd", "bits": "x" * 4096}
            for _ in range(2000):  # never read: backlog grows past the limit
                srv.publish(big)
                if not srv.subscribers:
                    break
            self.assertFalse(srv.subscribers)
            s.close()
            await srv.close()
        with self.assertLogs("g13ctl.ipc", "WARNING"):
            asyncio.run(go())

    def test_stale_socket_replaced_live_one_refused(self):
        async def go():
            stale = socket.socket(socket.AF_UNIX)
            stale.bind(str(self.path))
            stale.close()  # file stays, nobody listens
            srv = ipc.IPCServer(lambda req: None)  # type: ignore[arg-type]
            await srv.start(self.path)
            other = ipc.IPCServer(lambda req: None)  # type: ignore[arg-type]
            with self.assertRaises(ipc.SocketInUse):
                await other.start(self.path)
            await srv.close()
        asyncio.run(go())


class TestNotificationIds(unittest.TestCase):
    def test_reply_id_attached_to_first_copy(self):
        got: list[notifications.Notification] = []
        w = notifications.NotificationWatcher(got.append)
        call = {"type": "method_call", "cookie": 9, "sender": ":1.5", "member": "Notify",
                "payload": {"data": ["vol", 0, "", "Volume", "", [], {"value": {"type": "i", "data": 40}}, 1000]}}
        reply = {"type": "method_return", "reply_cookie": 9, "destination": ":1.5",
                 "payload": {"type": "u", "data": [598]}}
        w.handle_line(json.dumps(call))
        w.handle_line(json.dumps(reply))
        self.assertEqual(got[0].id, 598)
        self.assertEqual(got[0].replaces_id, 598)
        # an unrelated reply (other caller / other method) changes nothing
        w.handle_line(json.dumps({**reply, "destination": ":1.9", "payload": {"data": [1]}}))
        self.assertEqual(got[0].id, 598)

    def test_garbage_lines(self):
        self.assertIsNone(notifications.parse_monitor_line("[1, 2]"))
        self.assertIsNone(notifications.parse_monitor_line('{"type": "method_call", "member": "Notify", "payload": 5}'))
        w = notifications.NotificationWatcher(lambda n: None)
        w.handle_line('"just a string"')
        w.handle_line("{broken")


class TestHyprland(unittest.TestCase):
    def test_watcher_survives_long_lines_and_callback_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            sock = os.path.join(tmp, ".socket2.sock")
            seen: list[str] = []

            def on_focus(cls, title):
                seen.append(cls)
                if cls == "boom":
                    raise RuntimeError("callback bug")

            async def serve(reader, writer):
                writer.write(b"activewindow>>boom,x\n")
                writer.write(b"activewindow>>a," + b"t" * (2 << 20) + b"\n")
                writer.write(b"activewindow>>kitty,shell\n")
                await writer.drain()
                writer.close()

            async def go():
                server = await asyncio.start_unix_server(serve, path=sock)
                w = hyprland.HyprlandWatcher(on_focus)
                with mock.patch.object(hyprland, "socket_path", return_value=sock):
                    task = asyncio.create_task(w.run())
                    for _ in range(200):
                        await asyncio.sleep(0.01)
                        if "kitty" in seen:
                            break
                    task.cancel()
                server.close()
                self.assertIn("boom", seen)
                self.assertIn("kitty", seen)

            with self.assertLogs("g13ctl.hyprland", "ERROR"):
                asyncio.run(go())


class TestDeviceDiscovery(unittest.TestCase):
    def _mk(self, root: str, inp: str, ev: str, name: str, abs_caps: str) -> None:
        d = os.path.join(root, "input", inp)
        os.makedirs(os.path.join(d, ev))
        os.makedirs(os.path.join(d, "capabilities"))
        Path(d, "name").write_text(name + "\n")
        Path(d, "capabilities", "abs").write_text(abs_caps + "\n")

    def test_stick_found_by_abs_capability(self):
        with tempfile.TemporaryDirectory() as tmp:
            hid = os.path.join(tmp, "0003:046D:C21C.0001")
            os.makedirs(os.path.join(hid, "hidraw", "hidraw3"))
            self._mk(hid, "input9", "event9", "Logitech G13", "3")
            self._mk(hid, "input10", "event10", "Logitech G13 Keys", "0")
            with mock.patch.object(device, "HID_GLOB", os.path.join(tmp, "0003:046D:C21C.*")):
                p = device.find_g13()
        assert p is not None
        self.assertEqual(p.stick_event, "/dev/input/event9")
        self.assertEqual(p.keys_event, "/dev/input/event10")
        self.assertEqual(p.events, ["/dev/input/event9", "/dev/input/event10"])
        self.assertEqual(p.hidraw, "/dev/hidraw3")


class TestStatsAndMedia(unittest.TestCase):
    def test_net_rate_never_negative(self):
        s = stats.Stats.__new__(stats.Stats)
        s._prev_net = None
        dev1 = "h\nh\n  eth0: 5000 0 0 0 0 0 0 0 9000 0 0 0 0 0 0 0\n  tun0: 7000 0 0 0 0 0 0 0 7000 0 0 0 0 0 0 0\n"
        dev2 = "h\nh\n  eth0: 5100 0 0 0 0 0 0 0 9100 0 0 0 0 0 0 0\n"
        with mock.patch.object(stats, "_read", side_effect=[dev1, dev2]):
            s._net()
            rx, tx = s._net()
        self.assertGreaterEqual(rx, 0.0)
        self.assertGreaterEqual(tx, 0.0)

    def test_cpu_missing_proc(self):
        s = stats.Stats.__new__(stats.Stats)
        s._prev_cpu = None
        with mock.patch.object(stats, "_read", return_value=None):
            self.assertEqual(s._cpu(), 0.0)

    def test_now_playing_tolerates_odd_metadata(self):
        async def fake_busctl(*args):
            if args[0] == "list":
                return [{"name": "org.mpris.MediaPlayer2.odd"}, "junk"]
            prop = args[-1]
            return {
                "PlaybackStatus": {"type": "s", "data": "Playing"},
                "Metadata": {"type": "a{sv}", "data": {
                    "xesam:title": {"type": "s", "data": "T"},
                    "xesam:artist": {"type": "as", "data": ["A", 3]},
                    "mpris:length": {"type": "s", "data": "not-a-number"},
                }},
                "Position": {"type": "x", "data": 5_000_000},
            }[prop]

        with mock.patch.object(media, "_busctl", fake_busctl):
            np = asyncio.run(media.now_playing())
        assert np is not None
        self.assertEqual((np.title, np.artist, np.length_s, np.position_s), ("T", "A, 3", 0.0, 5.0))


class TestActionsAndRecorder(unittest.TestCase):
    def test_cancelled_text_releases_keys(self):
        async def go():
            out = FakeOutput()
            t = asyncio.create_task(actions.type_text(out, "ABCDEF"))
            await asyncio.sleep(actions.TAP_DELAY * 1.5)
            t.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await t
            self.assertEqual(dict(out.held), {})

        asyncio.run(go())

    def test_cancelled_macro_text_step_releases_keys(self):
        async def go():
            host = type("H", (), {})()
            host.out = FakeOutput()
            m = actions.build({"type": "macro", "steps": [["text", "HELLO"]], "repeat": "while_held"})
            await m.press(host)
            await asyncio.sleep(actions.TAP_DELAY * 2.5)
            await m.release(host)
            await asyncio.sleep(0.01)
            self.assertEqual(dict(host.out.held), {})

        asyncio.run(go())

    def test_recorder_target_does_not_swallow_releases(self):
        rec = recorder.Recorder(lambda on: None, lambda box: None, lambda k, s: None)
        rec.on_g13_key("MR", 1)
        self.assertFalse(rec.on_g13_key("G1", 0))
        self.assertTrue(rec.on_g13_key("G2", 1))
        rec.begin()  # ignored while recording
        self.assertEqual(rec.state, recorder.Recorder.RECORDING)

    def test_key_action_accepts_non_string(self):
        a = actions.build({"type": "key", "keys": 1})
        self.assertEqual(a.codes, [K.key_code("1")])  # type: ignore[attr-defined]


if __name__ == "__main__":
    unittest.main()
