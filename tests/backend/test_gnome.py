"""GNOME focus source against a fake ``org.gnome.Shell`` (with or without our
extension's object) on a private dbus-daemon. The real GNOME Shell is covered
by the manual ``tests/backend/gnome_nested.py``."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from gi.repository import Gio, GLib

from tests.tray.test_tray import new_connection, spin
from vibemapp import desktop
from vibemapp.backend.focus import GnomeFocusWatcher, create_focus_watcher
from vibemapp.backend.focus.events import parse_event
from vibemapp.backend.focus.gnome import EXTENSION_UUID, SHELL_IFACE, SHELL_PATH
from vibemapp.models import RunningApp

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXTENSION_DIR = os.path.join(ROOT, "data", "gnome-shell", EXTENSION_UUID)

SHELL_XML = f"""
<node><interface name="{SHELL_IFACE}">
  <method name="Hello"/>
  <signal name="Event"><arg type="s"/></signal>
</interface></node>
"""


class DesktopTests(unittest.TestCase):
    def test_gnome(self) -> None:
        for value in ("GNOME", "ubuntu:GNOME", "GNOME-Classic:GNOME"):
            self.assertEqual(desktop.current_desktop({"XDG_CURRENT_DESKTOP": value}),
                             desktop.GNOME, value)
        self.assertIsInstance(create_focus_watcher(tempfile.gettempdir(), environ={
            "XDG_CURRENT_DESKTOP": "GNOME"}), GnomeFocusWatcher)

    def test_bye(self) -> None:
        self.assertEqual(parse_event('{"type": "bye"}'), {"type": "bye"})


class ExtensionFilesTests(unittest.TestCase):
    def test_metadata(self) -> None:
        with open(os.path.join(EXTENSION_DIR, "metadata.json")) as f:
            meta = json.load(f)
        self.assertEqual(meta["uuid"], EXTENSION_UUID)
        self.assertIn("51", meta["shell-version"])
        for key in ("name", "description", "url"):
            self.assertTrue(meta[key], key)

    def test_extension_uses_our_names(self) -> None:
        with open(os.path.join(EXTENSION_DIR, "extension.js")) as f:
            js = f.read()
        self.assertIn(f"'{SHELL_PATH}'", js)
        self.assertIn(f'name="{SHELL_IFACE}"', js)
        for event in ("'focus'", "'title'", "'windows'", "'bye'"):
            self.assertIn(f"type: {event}", js)


class FakeShell:
    """Owns ``org.gnome.Shell``; with ``extension`` it exports our object,
    answers ``Hello`` and can emit events."""

    def __init__(self, address: str, extension: bool = True) -> None:
        self.conn = new_connection(address)
        self.hellos = 0
        self.reg = 0
        if extension:
            self.enable()
        self.owned = False
        self.own_id = Gio.bus_own_name_on_connection(
            self.conn, "org.gnome.Shell", Gio.BusNameOwnerFlags.NONE,
            lambda *_a: setattr(self, "owned", True), None)

    def enable(self) -> None:
        node = Gio.DBusNodeInfo.new_for_xml(SHELL_XML)
        self.reg = self.conn.register_object(SHELL_PATH, node.interfaces[0], self._call,
                                             None, None)

    def _call(self, _c, _sender, _path, _iface, method, _params, invocation) -> None:
        self.hellos += 1
        invocation.return_value(None)

    def emit(self, conn: Gio.DBusConnection | None = None, **event) -> None:
        (conn or self.conn).emit_signal(None, SHELL_PATH, SHELL_IFACE, "Event",
                                        GLib.Variant("(s)", (json.dumps(event),)))

    def stop(self) -> None:
        if self.own_id:
            Gio.bus_unown_name(self.own_id)
            self.own_id = 0
            if self.reg:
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
        self.conn = new_connection(self.address)
        self.addCleanup(self.conn.close_sync, None)
        self.watcher = GnomeFocusWatcher(bus=self.conn)
        self.addCleanup(self.watcher.stop)
        self.shells: list[FakeShell] = []
        self.events: list[tuple] = []
        self.watcher.connect("focus-changed",
                             lambda _w, c, t: self.events.append(("focus", c, t)))
        self.watcher.connect("availability-changed",
                             lambda _w, a: self.events.append(("available", a)))

    def tearDown(self) -> None:
        for shell in self.shells:
            shell.stop()

    def shell(self, **kw) -> FakeShell:
        shell = FakeShell(self.address, **kw)
        self.shells.append(shell)
        self.assertTrue(spin(lambda: shell.owned))
        return shell

    def test_hello_then_events(self) -> None:
        shell = self.shell()
        self.watcher.start()
        self.assertTrue(spin(lambda: shell.hellos == 1))
        self.assertFalse(self.watcher.available())     # until an event arrives
        shell.emit(type="focus", **{"class": "org.gnome.Nautilus"}, title="Home", pid=42,
                   output="")
        self.assertTrue(spin(lambda: self.watcher.current() == ("org.gnome.Nautilus", "Home")))
        self.assertEqual(self.events, [("available", True), ("focus", "org.gnome.Nautilus",
                                                             "Home")])
        self.assertEqual(self.watcher.current_pid(), 42)
        self.assertIsNone(self.watcher.current_monitor())
        shell.emit(type="title", title="Downloads")
        shell.emit(type="windows", windows=[{"class": "org.gnome.Nautilus", "title": "x"}])
        self.assertTrue(spin(lambda: self.watcher.list_running_apps() != []))
        self.assertEqual(self.watcher.current(), ("org.gnome.Nautilus", "Downloads"))
        self.assertEqual(self.watcher.list_running_apps(),
                         [RunningApp("org.gnome.Nautilus", "x")])
        shell.emit(type="bye")
        self.assertTrue(spin(lambda: not self.watcher.available()))

    def test_extension_enabled_later(self) -> None:
        shell = self.shell(extension=False)
        self.watcher.start()
        spin(lambda: False, 0.2)
        self.assertFalse(self.watcher.available())
        shell.enable()
        shell.emit(type="focus", **{"class": "kitty"}, title="", pid=1, output="")
        self.assertTrue(spin(self.watcher.available))

    def test_others_are_ignored(self) -> None:
        self.shell()
        self.watcher.start()
        other = new_connection(self.address)
        self.addCleanup(other.close_sync, None)
        FakeShell.emit(None, conn=other, type="focus", **{"class": "evil"})
        spin(lambda: False, 0.2)
        self.assertIsNone(self.watcher.current())

    def test_shell_restart(self) -> None:
        shell = self.shell()
        self.watcher.start()
        shell.emit(type="focus", **{"class": "kitty"}, title="", pid=1, output="")
        self.assertTrue(spin(self.watcher.available))
        shell.stop()
        self.assertTrue(spin(lambda: not self.watcher.available()))
        shell2 = self.shell()
        self.assertTrue(spin(lambda: shell2.hellos == 1))

    def test_stop(self) -> None:
        shell = self.shell()
        self.watcher.start()
        shell.emit(type="focus", **{"class": "kitty"}, title="", pid=1, output="")
        self.assertTrue(spin(self.watcher.available))
        self.watcher.stop()
        self.assertFalse(self.watcher.available())
        shell.emit(type="focus", **{"class": "other"}, title="", pid=1, output="")
        spin(lambda: False, 0.1)
        self.assertEqual(self.watcher.current(), ("kitty", ""))


if __name__ == "__main__":
    unittest.main()
