"""KWin focus source: event parsing, script rendering, and the load/report flow
against a fake ``org.kde.KWin`` on a private dbus-daemon. The real KWin is
covered by the manual ``tests/backend/kwin_nested.py``."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from gi.repository import Gio, GLib

from tests.tray.test_tray import new_connection, spin
from vibemapp.backend.focus import (HyprlandFocusWatcher, KWinFocusWatcher, NullFocusWatcher,
                                    create_focus_watcher)
from vibemapp.backend.focus.kwin import (KWIN_IFACE, KWIN_PATH, parse_event, plugin_name,
                                         render_script)
from vibemapp.models import RunningApp

SCRIPTING_XML = """
<node><interface name="org.kde.kwin.Scripting">
  <method name="loadScript"><arg type="s" direction="in"/><arg type="s" direction="in"/>
    <arg type="i" direction="out"/></method>
  <method name="unloadScript"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
  <method name="start"/>
</interface></node>
"""


class ParseTests(unittest.TestCase):
    def test_focus(self) -> None:
        e = parse_event(json.dumps({"type": "focus", "class": "kitty", "title": "nvim, a",
                                    "pid": 42, "output": "DP-1"}))
        self.assertEqual(e, {"type": "focus", "class": "kitty", "title": "nvim, a",
                             "pid": 42, "output": "DP-1"})

    def test_focus_nothing_and_bad_fields(self) -> None:
        e = parse_event(json.dumps({"type": "focus", "class": None, "pid": True}))
        self.assertEqual((e["class"], e["title"], e["pid"], e["output"]), ("", "", None, ""))
        self.assertIsNone(parse_event(json.dumps({"type": "focus", "pid": -3}))["pid"])
        self.assertEqual(parse_event(json.dumps({"type": "focus", "pid": 7.0}))["pid"], 7)

    def test_windows_dedup_and_skip_classless(self) -> None:
        e = parse_event(json.dumps({"type": "windows", "windows": [
            {"class": "kitty", "title": "nvim"}, {"class": "", "title": "ghost"},
            {"class": "firefox", "title": "Docs"}, {"class": "kitty", "title": "htop"}, 5]}))
        self.assertEqual(e["windows"], [RunningApp("kitty", "nvim"), RunningApp("firefox", "Docs")])

    def test_unknown_or_broken(self) -> None:
        for text in ("", "[]", "not json", '{"type":"bogus"}', '{"type":"windows"}'):
            self.assertIsNone(parse_event(text), text)


class ScriptTests(unittest.TestCase):
    def test_render_fills_placeholders(self) -> None:
        js = render_script(":1.42")
        self.assertIn('var SERVICE = ":1.42";', js)
        self.assertIn(KWIN_PATH, js)
        self.assertIn(KWIN_IFACE, js)
        self.assertNotIn("@", js)

    def test_render_rejects_non_bus_names(self) -> None:
        with self.assertRaises(ValueError):
            render_script('x"; evil(); "')

    def test_plugin_name_per_app_id(self) -> None:
        self.assertEqual(plugin_name(False), "vibemapp-focus")
        self.assertEqual(plugin_name(True), "vibemapp-focus-devel")


class FactoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runtime = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runtime)

    def test_plasma_session(self) -> None:
        for env in ({"XDG_CURRENT_DESKTOP": "KDE"}, {"XDG_CURRENT_DESKTOP": "foo:kde"},
                    {"KDE_FULL_SESSION": "true"}):
            self.assertIsInstance(create_focus_watcher(self.runtime, environ=env),
                                  KWinFocusWatcher, env)

    def test_hyprland_session_wins(self) -> None:
        env = {"XDG_CURRENT_DESKTOP": "KDE", "HYPRLAND_INSTANCE_SIGNATURE": "abc"}
        self.assertIsInstance(create_focus_watcher(self.runtime, environ=env),
                              HyprlandFocusWatcher)

    def test_other_desktop(self) -> None:
        self.assertIsInstance(create_focus_watcher(self.runtime, environ={
            "XDG_CURRENT_DESKTOP": "GNOME"}), NullFocusWatcher)


class FakeKWin:
    """Owns ``org.kde.KWin`` and serves ``/Scripting``; can report focus as
    a loaded script would."""

    def __init__(self, address: str, load_result: int = 0) -> None:
        self.conn = new_connection(address)
        self.calls: list[tuple] = []
        self.load_result = load_result
        node = Gio.DBusNodeInfo.new_for_xml(SCRIPTING_XML)
        self.reg = self.conn.register_object("/Scripting", node.interfaces[0], self._call,
                                             None, None)
        self.owned = False
        self.own_id = Gio.bus_own_name_on_connection(
            self.conn, "org.kde.KWin", Gio.BusNameOwnerFlags.NONE,
            lambda *_a: setattr(self, "owned", True), None)

    def _call(self, _c, _sender, _path, _iface, method, params, invocation) -> None:
        self.calls.append((method, *params.unpack()))
        if method == "loadScript":
            invocation.return_value(GLib.Variant("(i)", (self.load_result,)))
        elif method == "unloadScript":
            invocation.return_value(GLib.Variant("(b)", (True,)))
        else:
            invocation.return_value(None)

    def methods(self) -> list[str]:
        return [c[0] for c in self.calls]

    def report(self, service: str, conn: Gio.DBusConnection | None = None, **event) -> bool:
        """Call ``Event`` (async: the watcher answers on this same main loop)."""
        conn = conn or self.conn
        result: list[bool] = []

        def done(c, res) -> None:
            try:
                c.call_finish(res)
                result.append(True)
            except GLib.Error:
                result.append(False)
        conn.call(service, KWIN_PATH, KWIN_IFACE, "Event",
                  GLib.Variant("(s)", (json.dumps(event),)), None,
                  Gio.DBusCallFlags.NONE, 1000, None, done)
        spin(lambda: bool(result))
        return bool(result and result[0])

    def stop(self) -> None:
        if self.own_id:
            Gio.bus_unown_name(self.own_id)
            self.own_id = 0
            self.conn.unregister_object(self.reg)
            self.conn.close_sync(None)


@unittest.skipUnless(shutil.which("dbus-daemon"), "dbus-daemon not installed")
class WatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.daemon = subprocess.Popen(
            ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        cls.address = cls.daemon.stdout.readline().strip()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.daemon.terminate()
        cls.daemon.wait(timeout=5)
        cls.daemon.stdout.close()

    def setUp(self) -> None:
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.conn = new_connection(self.address)
        self.addCleanup(self.conn.close_sync, None)
        self.watcher = KWinFocusWatcher(bus=self.conn, script_dir=self.dir,
                                        plugin="vibemapp-focus-test")
        self.addCleanup(self.watcher.stop)
        self.kwins: list[FakeKWin] = []
        self.events: list[tuple] = []
        w = self.watcher
        w.connect("focus-changed", lambda _w, c, t: self.events.append(("focus", c, t)))
        w.connect("availability-changed", lambda _w, a: self.events.append(("available", a)))
        w.connect("monitor-changed", lambda _w, m: self.events.append(("monitor", m)))

    def tearDown(self) -> None:
        for k in self.kwins:
            k.stop()

    def kwin(self, **kw) -> FakeKWin:
        k = FakeKWin(self.address, **kw)
        self.kwins.append(k)
        self.assertTrue(spin(lambda: k.owned))
        return k

    @property
    def me(self) -> str:
        return self.conn.get_unique_name()

    def test_loads_script_then_reports(self) -> None:
        k = self.kwin()
        self.watcher.start()
        self.assertTrue(spin(lambda: "start" in k.methods()))
        self.assertEqual(k.methods(), ["unloadScript", "loadScript", "start"])
        path = os.path.join(self.dir, "vibemapp-focus-test.js")
        self.assertEqual(k.calls[1][1:], (path, "vibemapp-focus-test"))
        with open(path) as f:
            self.assertIn(f'var SERVICE = "{self.me}";', f.read())
        self.assertFalse(self.watcher.available())   # until the script reports

        self.assertTrue(k.report(self.me, type="focus", **{"class": "kitty"}, title="nvim",
                                 pid=99, output="DP-1"))
        self.assertTrue(spin(lambda: self.watcher.current() == ("kitty", "nvim")))
        self.assertEqual(self.events, [("available", True), ("monitor", "DP-1"),
                                       ("focus", "kitty", "nvim")])
        self.assertEqual(self.watcher.current_pid(), 99)

        k.report(self.me, type="title", title="htop")
        k.report(self.me, type="output", output="HDMI-A-1")
        k.report(self.me, type="windows", windows=[{"class": "kitty", "title": "htop"}])
        self.assertTrue(spin(lambda: self.watcher.list_running_apps() != []))
        self.assertEqual(self.watcher.current(), ("kitty", "htop"))
        self.assertEqual(self.watcher.current_monitor(), "HDMI-A-1")
        self.assertEqual(self.watcher.list_running_apps(), [RunningApp("kitty", "htop")])

        k.report(self.me, type="focus", **{"class": ""}, title="", pid=0, output="")
        self.assertTrue(spin(lambda: self.watcher.current() == ("", "")))
        self.assertIsNone(self.watcher.current_pid())
        self.assertEqual(self.watcher.current_monitor(), "HDMI-A-1")  # kept

        self.watcher.stop()
        self.assertTrue(spin(lambda: k.methods()[-1] == "unloadScript"))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.events[-1], ("available", False))

    def test_only_kwin_may_report(self) -> None:
        k = self.kwin()
        self.watcher.start()
        self.assertTrue(spin(lambda: "start" in k.methods()))
        other = new_connection(self.address)
        self.addCleanup(other.close_sync, None)
        self.assertFalse(k.report(self.me, conn=other, type="focus", **{"class": "evil"}))
        spin(lambda: False, 0.1)
        self.assertIsNone(self.watcher.current())
        self.assertFalse(self.watcher.available())

    def test_refused_script_stays_unavailable(self) -> None:
        k = self.kwin(load_result=-1)
        self.watcher.start()
        self.assertTrue(spin(lambda: "loadScript" in k.methods()))
        spin(lambda: False, 0.1)
        self.assertNotIn("start", k.methods())
        self.assertFalse(self.watcher.available())

    def test_kwin_restart_reloads(self) -> None:
        self.watcher.start()
        spin(lambda: False, 0.1)
        self.assertFalse(self.watcher.available())     # no KWin yet
        k = self.kwin()
        self.assertTrue(spin(lambda: "start" in k.methods()))
        k.report(self.me, type="focus", **{"class": "kitty"}, title="", pid=1, output="")
        self.assertTrue(spin(self.watcher.available))
        k.stop()
        self.assertTrue(spin(lambda: not self.watcher.available()))
        k2 = self.kwin()
        self.assertTrue(spin(lambda: "start" in k2.methods()))
        self.assertEqual(k2.methods(), ["unloadScript", "loadScript", "start"])


if __name__ == "__main__":
    unittest.main()
