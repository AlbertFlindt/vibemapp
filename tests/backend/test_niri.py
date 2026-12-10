"""niri focus source: the event-stream state, the socket client and the factory.
The real compositor is covered by the manual ``tests/backend/wayland_nested.py``."""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest

from vibemapp import desktop
from vibemapp.backend.focus import NiriFocusWatcher, create_focus_watcher
from vibemapp.backend.focus.niri import NiriState, find_niri_socket

from ._util import spin


def window(wid: int, app_id: str, title: str = "", focused: bool = False, ws: int = 1,
           pid: int | None = 100, secs: int = 0) -> dict:
    return {"id": wid, "app_id": app_id, "title": title, "pid": pid, "workspace_id": ws,
            "is_focused": focused, "is_floating": False,
            "focus_timestamp": {"secs": secs, "nanos": 0}}


WORKSPACES = {"WorkspacesChanged": {"workspaces": [
    {"id": 1, "idx": 1, "output": "DP-1", "is_active": True, "is_focused": True},
    {"id": 2, "idx": 1, "output": "HDMI-A-1", "is_active": True, "is_focused": False}]}}


class StateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.s = NiriState()
        self.s.handle(WORKSPACES)

    def test_initial_windows(self) -> None:
        self.assertFalse(self.s.ready)
        self.s.handle({"WindowsChanged": {"windows": [
            window(1, "kitty", "nvim", secs=5), window(2, "firefox", "Docs", focused=True,
                                                       ws=2, pid=42, secs=9)]}})
        self.assertTrue(self.s.ready)
        self.assertEqual(self.s.focus(), ("firefox", "Docs", 42))
        self.assertEqual(self.s.monitor(), "HDMI-A-1")
        self.assertEqual([a.app_class for a in self.s.running_apps()], ["firefox", "kitty"])

    def test_opened_focused_window_takes_focus(self) -> None:
        self.s.handle({"WindowsChanged": {"windows": [window(1, "kitty", focused=True)]}})
        self.s.handle({"WindowOpenedOrChanged": {"window": window(2, "foot", "sh", focused=True)}})
        self.assertEqual(self.s.focus()[0], "foot")
        # A title change of an unfocused window doesn't move focus.
        self.s.handle({"WindowOpenedOrChanged": {"window": window(1, "kitty", "new")}})
        self.assertEqual(self.s.focus()[0], "foot")
        # The focused window reported unfocused: nothing focused.
        self.s.handle({"WindowOpenedOrChanged": {"window": window(2, "foot", "sh")}})
        self.assertEqual(self.s.focus(), ("", "", None))

    def test_focus_change_close_and_order(self) -> None:
        self.s.handle({"WindowsChanged": {"windows": [
            window(1, "kitty", secs=9), window(2, "foot", secs=5, focused=True),
            window(3, "kitty", "second", secs=1)]}})
        self.s.handle({"WindowFocusChanged": {"id": 3}})
        self.assertEqual(self.s.focus()[:2], ("kitty", "second"))
        # Focus seen here wins over niri's (delayed) timestamps.
        self.assertEqual([(a.app_class, a.title) for a in self.s.running_apps()],
                         [("kitty", "second"), ("foot", "")])
        self.s.handle({"WindowClosed": {"id": 3}})
        self.assertEqual(self.s.focus(), ("", "", None))
        self.s.handle({"WindowFocusChanged": {"id": None}})
        self.assertEqual(self.s.focus(), ("", "", None))
        self.assertEqual(self.s.monitor(), "DP-1")      # the focused workspace's
        self.s.handle({"WindowFocusTimestampChanged": {"id": 1, "focus_timestamp":
                                                       {"secs": 1, "nanos": 0}}})
        self.assertEqual([a.app_class for a in self.s.running_apps()], ["foot", "kitty"])

    def test_workspace_activated(self) -> None:
        self.s.handle({"WorkspaceActivated": {"id": 2, "focused": True}})
        self.assertEqual(self.s.monitor(), "HDMI-A-1")
        self.s.handle({"WorkspaceActivated": {"id": 1, "focused": False}})
        self.assertEqual(self.s.monitor(), "HDMI-A-1")

    def test_ignores_junk(self) -> None:
        for event in ({}, {"KeyboardLayoutsChanged": {}}, {"WindowsChanged": {"windows": 3}},
                      {"WindowOpenedOrChanged": {"window": {"id": "x"}}},
                      {"WindowFocusChanged": 7}, {"a": {}, "b": {}}):
            self.assertFalse(self.s.handle(event), event)
        self.s.handle({"WindowsChanged": {"windows": [
            {"id": 1, "app_id": None, "title": 3, "pid": -1, "is_focused": True}]}})
        self.assertEqual(self.s.focus(), ("", "", None))


class FakeNiri:
    """A niri IPC socket: answers ``"EventStream"`` and streams what ``emit`` sends."""

    def __init__(self, path: str, reply: str = '{"Ok":"Handled"}') -> None:
        self.path = path
        self.reply = reply
        self.requests: list[bytes] = []
        self.clients: list[socket.socket] = []
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(path)
        self._srv.listen(8)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                c, _ = self._srv.accept()
            except OSError:
                return
            c.settimeout(1)
            try:
                req = c.recv(1024)
            except OSError:
                req = b""
            if not req:          # liveness probe
                c.close()
                continue
            self.requests.append(req)
            c.sendall(self.reply.encode() + b"\n")
            self.clients.append(c)

    def emit(self, *events: dict) -> None:
        data = "".join(json.dumps(e) + "\n" for e in events).encode()
        for c in list(self.clients):
            c.sendall(data[:7])
            c.sendall(data[7:])

    def shutdown(self) -> None:
        for s in (self._srv, *self.clients):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


class WatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.runtime = self._tmp.name
        self.path = os.path.join(self.runtime, "niri.wayland-1.123.sock")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_find_socket(self) -> None:
        self.assertIsNone(find_niri_socket(self.runtime))
        server = FakeNiri(self.path)
        try:
            self.assertEqual(find_niri_socket(self.runtime), self.path)
            self.assertEqual(find_niri_socket(self.runtime, "/nonexistent"), self.path)
            self.assertEqual(find_niri_socket("/nonexistent", self.path), self.path)
        finally:
            server.shutdown()

    def test_stream(self) -> None:
        server = FakeNiri(self.path)
        w = NiriFocusWatcher(runtime_dir=self.runtime, socket_path="")
        focus: list[tuple] = []
        monitors: list[str] = []
        w.connect("focus-changed", lambda _w, c, t: focus.append((c, t, w.current_pid())))
        w.connect("monitor-changed", lambda _w, m: monitors.append(m))
        try:
            w.start()
            self.assertTrue(spin(w.available))
            self.assertEqual(server.requests, [b'"EventStream"\n'])
            server.emit(WORKSPACES)       # no focus until the windows are known
            server.emit({"WindowsChanged": {"windows": [
                window(1, "kitty", "nvim", focused=True, pid=7)]}})
            self.assertTrue(spin(lambda: focus == [("kitty", "nvim", 7)]))
            self.assertEqual(monitors, ["DP-1"])
            server.emit({"WindowOpenedOrChanged": {"window": window(
                2, "firefox", "Docs", focused=True, ws=2, pid=8)}})
            self.assertTrue(spin(lambda: w.current() == ("firefox", "Docs")))
            self.assertEqual(w.current_monitor(), "HDMI-A-1")
            self.assertEqual([a.app_class for a in w.list_running_apps()], ["firefox", "kitty"])
            # niri restarts: unavailable, then back on the new socket.
            server.shutdown()
            self.assertTrue(spin(lambda: not w.available()))
            server = FakeNiri(self.path)
            self.assertTrue(spin(w.available, timeout=3))
        finally:
            w.stop()
            server.shutdown()
        self.assertFalse(w.available())

    def test_refused(self) -> None:
        server = FakeNiri(self.path, reply='{"Err":"no"}')
        w = NiriFocusWatcher(runtime_dir=self.runtime, socket_path="")
        try:
            w.start()
            self.assertTrue(spin(lambda: len(server.requests) >= 1))
            self.assertFalse(spin(w.available, timeout=0.3))
        finally:
            w.stop()
            server.shutdown()


class FactoryTests(unittest.TestCase):
    def test_desktop(self) -> None:
        self.assertEqual(desktop.current_desktop({"XDG_CURRENT_DESKTOP": "niri"}), desktop.NIRI)
        self.assertEqual(desktop.current_desktop({"NIRI_SOCKET": "/x"}), desktop.NIRI)

    def test_factory(self) -> None:
        with tempfile.TemporaryDirectory() as runtime:
            self.assertIsInstance(create_focus_watcher(runtime, environ={
                "XDG_CURRENT_DESKTOP": "niri"}), NiriFocusWatcher)
            server = FakeNiri(os.path.join(runtime, "niri.wayland-1.9.sock"))
            try:
                self.assertIsInstance(create_focus_watcher(runtime, environ={}),
                                      NiriFocusWatcher)
            finally:
                server.shutdown()


if __name__ == "__main__":
    unittest.main()
