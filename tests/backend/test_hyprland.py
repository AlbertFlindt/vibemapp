from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest

from vibemapp.backend.focus import NullFocusWatcher, create_focus_watcher
from vibemapp.backend.focus.hyprland import (HyprlandFocusWatcher,
                                                    find_hyprland_instance,
                                                    is_zsa_keyboard,
                                                    parse_active_workspace_json,
                                                    parse_activelayout,
                                                    parse_activewindow,
                                                    parse_activewindow_json,
                                                    parse_clients_json, parse_event_line,
                                                    parse_focusedmon, parse_monitors_json,
                                                    parse_workspaces_json, pick_keyboard)
from vibemapp.backend.focus.xkb import layout_names, parse_rules_list

from ._util import drain, spin

CLIENTS = [
    {"address": "0x1", "class": "firefox", "title": "Tab, with, commas", "focusHistoryID": 1},
    {"address": "0x2", "class": "kitty", "title": "nvim", "focusHistoryID": 0},
    {"address": "0x3", "class": "kitty", "title": "htop", "focusHistoryID": 2},
    {"address": "0x4", "class": "", "title": "ghost", "focusHistoryID": 3},
]


class FakeHyprland:
    """Serves .socket.sock (j/ queries) and .socket2.sock (event stream)."""

    def __init__(self, runtime: str, sig: str = "abc_123_456",
                 active: dict | None = None) -> None:
        self.dir = os.path.join(runtime, "hypr", sig)
        os.makedirs(self.dir, exist_ok=True)
        self.active = active if active is not None else {
            "address": "0x2", "class": "kitty", "title": "nvim, a, b"}
        self.queries: list[str] = []
        self.monitors = [{"name": "DP-1", "focused": False}, {"name": "HDMI-A-1", "focused": True}]
        self.workspaces = [{"id": 1, "name": "1"}]
        self.keyboards: list[dict] = []
        self.event_clients: list[socket.socket] = []
        self._cmd = self._listen(".socket.sock")
        self._evt = self._listen(".socket2.sock")
        self._stop = False
        threading.Thread(target=self._serve_cmd, daemon=True).start()
        threading.Thread(target=self._serve_evt, daemon=True).start()

    def _listen(self, name: str) -> socket.socket:
        path = os.path.join(self.dir, name)
        if os.path.exists(path):
            os.unlink(path)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(path)
        s.listen(8)
        return s

    def _serve_cmd(self) -> None:
        while not self._stop:
            try:
                c, _ = self._cmd.accept()
            except OSError:
                return
            with c:
                try:
                    q = c.recv(1024).decode()
                    if not q:          # liveness probe: connect + close
                        continue
                    self.queries.append(q)
                    if q == "j/activewindow":
                        c.sendall(json.dumps(self.active).encode())
                    elif q == "j/clients":
                        c.sendall(json.dumps(CLIENTS).encode())
                    elif q == "j/monitors":
                        c.sendall(json.dumps(self.monitors).encode())
                    elif q == "j/workspaces":
                        c.sendall(json.dumps(self.workspaces).encode())
                    elif q == "j/devices":
                        c.sendall(json.dumps({"keyboards": self.keyboards}).encode())
                    else:
                        c.sendall(b"unknown request")
                except OSError:
                    continue

    def _serve_evt(self) -> None:
        while not self._stop:
            try:
                c, _ = self._evt.accept()
            except OSError:
                return
            self.event_clients.append(c)

    def emit(self, *lines: str, split_at: int | None = None) -> None:
        data = "".join(l + "\n" for l in lines).encode()
        for c in list(self.event_clients):
            if split_at is None:
                c.sendall(data)
            else:
                c.sendall(data[:split_at])
                c.sendall(data[split_at:])

    def shutdown(self) -> None:
        self._stop = True
        for s in (self._cmd, self._evt, *self.event_clients):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()
        for name in (".socket.sock", ".socket2.sock"):
            try:
                os.unlink(os.path.join(self.dir, name))
            except OSError:
                pass


class ParseTests(unittest.TestCase):
    def test_event_line(self) -> None:
        self.assertEqual(parse_event_line("activewindow>>kitty,a>>b"), ("activewindow", "kitty,a>>b"))
        self.assertIsNone(parse_event_line("garbage"))

    def test_activewindow_first_comma(self) -> None:
        self.assertEqual(parse_activewindow("firefox,Hello, world, again"),
                         ("firefox", "Hello, world, again"))
        self.assertEqual(parse_activewindow(","), ("", ""))
        self.assertEqual(parse_activewindow(""), ("", ""))

    def test_json(self) -> None:
        self.assertEqual(parse_activewindow_json("{}"), ("", ""))
        self.assertEqual(parse_activewindow_json('{"class":"a","title":"b"}'), ("a", "b"))
        self.assertEqual(parse_activewindow_json("nope"), ("", ""))
        apps = parse_clients_json(json.dumps(CLIENTS))
        self.assertEqual([(a.app_class, a.title) for a in apps],
                         [("kitty", "nvim"), ("firefox", "Tab, with, commas")])


class MonitorParseTests(unittest.TestCase):
    def test_focusedmon(self) -> None:
        self.assertEqual(parse_focusedmon("DP-1,2"), "DP-1")
        self.assertEqual(parse_focusedmon("HDMI-A-1,my, workspace"), "HDMI-A-1")
        self.assertIsNone(parse_focusedmon(",3"))
        self.assertIsNone(parse_focusedmon(""))

    def test_monitors_json(self) -> None:
        self.assertEqual(parse_monitors_json(json.dumps(
            [{"name": "DP-1", "focused": False}, {"name": "DP-2", "focused": True}])), "DP-2")
        self.assertIsNone(parse_monitors_json('[{"name": "DP-1", "focused": false}]'))
        self.assertIsNone(parse_monitors_json("unknown request"))
        self.assertIsNone(parse_monitors_json('{"name": "DP-1"}'))


def monitors(active: str, special: str = "") -> list[dict]:
    """``j/monitors`` with ``active`` on the focused one."""
    return [{"name": "DP-1", "focused": False, "activeWorkspace": {"id": 9, "name": "9"},
             "specialWorkspace": {"id": 0, "name": ""}},
            {"name": "HDMI-A-1", "focused": True, "activeWorkspace": {"id": 1, "name": active},
             "specialWorkspace": {"id": -98 if special else 0, "name": special}}]


VOYAGER = {"name": "zsa-technology-labs-voyager", "layout": "us,dk", "variant": "",
           "active_keymap": "English (US)", "main": False}
LAPTOP = {"name": "at-translated-set-2-keyboard", "layout": "de", "variant": "",
          "active_keymap": "German", "main": True}


class DesktopParseTests(unittest.TestCase):
    def test_active_workspace(self) -> None:
        self.assertEqual(parse_active_workspace_json(json.dumps(monitors("web"))), "web")
        self.assertEqual(parse_active_workspace_json(json.dumps(monitors("1", "special:magic"))),
                         "special:magic")
        for bad in ("unknown request", "{}", '[{"focused": true}]', "[1]"):
            self.assertIsNone(parse_active_workspace_json(bad))

    def test_workspaces_sorted_numbers_first(self) -> None:
        text = json.dumps([{"name": n} for n in ("web", "10", "2", "special:magic", "2")])
        self.assertEqual(parse_workspaces_json(text), ["2", "10", "special:magic", "web"])
        self.assertEqual(parse_workspaces_json("nope"), [])

    def test_activelayout_and_keyboard_choice(self) -> None:
        self.assertEqual(parse_activelayout("kb,English (US, intl., with dead keys)"),
                         ("kb", "English (US, intl., with dead keys)"))
        self.assertTrue(is_zsa_keyboard(VOYAGER["name"]))
        self.assertFalse(is_zsa_keyboard(LAPTOP["name"]))
        self.assertIs(pick_keyboard([LAPTOP, VOYAGER]), VOYAGER)
        self.assertIs(pick_keyboard([{"name": "mouse"}, LAPTOP]), LAPTOP)
        self.assertIsNone(pick_keyboard([]))

    def test_xkb_names(self) -> None:
        names = parse_rules_list("! model\n  pc104 Generic\n! layout\n  us   English (US)\n"
                                 "  dk   Danish\n! variant\n"
                                 "  intl  us: English (US, intl.)\n! option\n  grp  Switching\n")
        self.assertEqual(layout_names("us,dk", "", names), ["English (US)", "Danish"])
        self.assertEqual(layout_names("us, dk", "intl,", names), ["English (US, intl.)", "Danish"])
        self.assertEqual(layout_names("xx,dk", "", names), ["Danish"])
        self.assertEqual(layout_names("", "", names), [])


class WatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = self.tmp.name
        self.server = FakeHyprland(self.runtime)
        self.watcher: HyprlandFocusWatcher | None = None
        self.focus: list[tuple[str, str]] = []
        self.avail: list[bool] = []

    def tearDown(self) -> None:
        if self.watcher is not None:
            self.watcher.stop()
        self.server.shutdown()
        drain(0.02)
        self.tmp.cleanup()

    def _start(self, signature: str | None = None) -> HyprlandFocusWatcher:
        w = HyprlandFocusWatcher(runtime_dir=self.runtime, signature=signature)
        w.connect("focus-changed", lambda _w, c, t: self.focus.append((c, t)))
        w.connect("availability-changed", lambda _w, a: self.avail.append(a))
        w.start()
        self.watcher = w
        return w

    def test_discovery_without_env(self) -> None:
        self.assertEqual(find_hyprland_instance(self.runtime, None), self.server.dir)
        self.assertEqual(find_hyprland_instance(self.runtime, "stale-sig"), self.server.dir)
        self.assertIsNone(find_hyprland_instance(os.path.join(self.runtime, "nope")))

    def test_initial_state_and_events(self) -> None:
        w = self._start()
        self.assertTrue(w.available())
        self.assertEqual(self.focus, [("kitty", "nvim, a, b")])
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        self.server.emit("workspace>>2", "activewindow>>firefox,YouTube, the, video",
                         "activewindowv2>>1", split_at=30)
        self.assertTrue(spin(lambda: len(self.focus) == 2))
        self.assertEqual(self.focus[-1], ("firefox", "YouTube, the, video"))
        # duplicate is dropped, title change on the active window is forwarded
        self.server.emit("activewindow>>firefox,YouTube, the, video",
                         "windowtitlev2>>1,New title", "windowtitlev2>>99,Other window")
        self.assertTrue(spin(lambda: len(self.focus) == 3))
        drain(0.05)
        self.assertEqual(self.focus[-1], ("firefox", "New title"))
        self.assertEqual(len(self.focus), 3)
        self.server.emit("activewindow>>,")
        self.assertTrue(spin(lambda: self.focus[-1] == ("", "")))
        apps = w.list_running_apps()
        self.assertEqual(apps[0].app_class, "kitty")
        self.assertTrue(all(q.startswith("j/") for q in self.server.queries))

    def test_reconnect_after_restart(self) -> None:
        w = self._start(signature="abc_123_456")
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        self.server.shutdown()
        self.assertTrue(spin(lambda: self.avail == [True, False]))
        self.assertFalse(w.available())
        # Hyprland comes back under a new signature with a different window.
        self.server = FakeHyprland(self.runtime, sig="new_999_1",
                                   active={"address": "0x9", "class": "gimp", "title": "img"})
        self.assertTrue(spin(lambda: w.available(), timeout=3.0))
        self.assertTrue(spin(lambda: self.focus[-1] == ("gimp", "img")))
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        self.server.emit("activewindow>>kitty,shell")
        self.assertTrue(spin(lambda: self.focus[-1] == ("kitty", "shell")))

    def test_focused_monitor(self) -> None:
        w = self._start()
        monitors: list[str] = []
        w.connect("monitor-changed", lambda _w, name: monitors.append(name))
        self.assertEqual(w.current_monitor(), "HDMI-A-1")     # from j/monitors
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        self.server.emit("focusedmon>>DP-1,3", "focusedmonv2>>DP-1,3",
                         "focusedmonv2>>HDMI-A-1,1")
        self.assertTrue(spin(lambda: monitors == ["DP-1", "HDMI-A-1"]))
        self.assertEqual(w.current_monitor(), "HDMI-A-1")
        self.assertIn("j/monitors", self.server.queries)

    def test_workspace_follows_the_focused_monitor(self) -> None:
        self.server.monitors = monitors("1")
        w = self._start()
        seen: list[str | None] = []
        w.connect("desktop-state-changed", lambda _w: seen.append(w.current_workspace()))
        self.assertEqual(w.current_workspace(), "1")
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        # The payload is a name in some Hyprland versions and an address in others.
        for state, event in ((monitors("3"), "workspace>>0x55d0c0"),
                             (monitors("3", "special:magic"), "activespecial>>special:magic,DP-1"),
                             (monitors("3"), "activespecial>>,DP-1"),
                             (monitors("web"), "renameworkspace>>3,web")):
            self.server.monitors = state
            n = len(seen)
            self.server.emit(event)
            self.assertTrue(spin(lambda: len(seen) > n), event)
        self.assertEqual(seen, ["3", "special:magic", "3", "web"])
        self.server.emit("workspace>>web")          # nothing new: no signal
        drain(0.05)
        self.assertEqual(len(seen), 4)
        self.server.workspaces = [{"name": "web"}, {"name": "2"}]
        self.assertEqual(w.list_workspaces(), ["2", "web"])

    def test_keyboard_layout_is_the_zsa_keyboards(self) -> None:
        self.server.keyboards = [LAPTOP, VOYAGER]
        w = self._start()
        seen: list[str | None] = []
        w.connect("desktop-state-changed", lambda _w: seen.append(w.current_keyboard_layout()))
        self.assertEqual(w.current_keyboard_layout(), "English (US)")
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        self.server.emit(f"activelayout>>{LAPTOP['name']},French",
                         f"activelayout>>{VOYAGER['name']},Danish",
                         f"activelayout>>{VOYAGER['name']},error")
        self.assertTrue(spin(lambda: bool(seen)))
        drain(0.05)
        self.assertEqual(seen, ["Danish"])
        self.assertIn("Danish", w.list_keyboard_layouts())
        self.assertTrue(all(q.startswith("j/") for q in self.server.queries))

    def test_query_refuses_dispatch(self) -> None:
        w = HyprlandFocusWatcher(runtime_dir=self.runtime)
        with self.assertRaises(ValueError):
            w.query("dispatch exec rm -rf ~")

    def test_factory(self) -> None:
        self.assertIsInstance(create_focus_watcher(self.runtime, environ={}), HyprlandFocusWatcher)
        empty = os.path.join(self.runtime, "empty")
        os.makedirs(empty)
        self.assertIsInstance(create_focus_watcher(empty, environ={}), NullFocusWatcher)


if __name__ == "__main__":
    unittest.main()


class PidTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.server = FakeHyprland(self.tmp.name, active={
            "address": "0x2", "class": "kitty", "title": "nvim", "pid": 1234})
        self.watcher = HyprlandFocusWatcher(runtime_dir=self.tmp.name)
        self.seen: list[tuple] = []
        self.watcher.connect("focus-changed", lambda w, c, t: self.seen.append(
            (c, t, w.current_pid())))
        self.watcher.start()

    def tearDown(self) -> None:
        self.watcher.stop()
        self.server.shutdown()
        drain(0.02)
        self.tmp.cleanup()

    def test_pid_resolved_before_emit(self) -> None:
        self.assertEqual(self.seen, [("kitty", "nvim", 1234)])
        self.assertTrue(spin(lambda: len(self.server.event_clients) == 1))
        self.server.active = {"address": "0x9", "class": "steam_app_1", "title": "Game",
                              "pid": 777}
        self.server.emit("activewindow>>steam_app_1,Game", "activewindowv2>>9")
        self.assertTrue(spin(lambda: self.seen[-1] == ("steam_app_1", "Game", 777)))
        # Hyprland already moved on (class mismatch): pid unknown rather than wrong.
        self.server.emit("activewindow>>firefox,Docs")
        self.assertTrue(spin(lambda: self.seen[-1] == ("firefox", "Docs", None)))
        # title change on the active window keeps the pid
        self.server.active = {"address": "0x9", "class": "steam_app_1", "title": "x", "pid": 777}
        self.server.emit("activewindow>>steam_app_1,Game")
        self.assertTrue(spin(lambda: self.seen[-1] == ("steam_app_1", "Game", 777)))
        self.server.emit("windowtitlev2>>9,Menu")
        self.assertTrue(spin(lambda: self.seen[-1] == ("steam_app_1", "Menu", 777)))
