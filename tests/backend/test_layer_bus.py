"""The layer on D-Bus and its command line, against a private dbus-daemon."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest

from gi.repository import Gio

from tests.tray.test_tray import new_connection
from vibemapp import cli
from vibemapp.appid import BASE_APP_ID
from vibemapp.layer_bus import INTERFACE, NONE, LayerBus, object_path
from vibemapp.mock_service import MockKeyboardService

from ._util import drain, spin

SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
PATH = object_path(BASE_APP_ID)


class ParseTests(unittest.TestCase):
    def test_wants_only_its_own_options(self) -> None:
        for argv in (["--layer"], ["--layer=2"], ["--json", "--layer"], ["--toggle-hold", "1"],
                     ["--hold-layer"], ["--release-layer"]):
            self.assertTrue(cli.wants(argv), argv)
        for argv in ([], ["--background"], ["--toggle-overlay"], ["--help"], ["--layers"]):
            self.assertFalse(cli.wants(argv), argv)

    def test_usage_errors(self) -> None:
        for argv in (["--layer", "x"], ["--layer", "-1"], ["--layer", "1", "--json"],
                     ["--hold-layer", "next"], ["--layer", "--release-layer"],
                     ["--toggle-hold", "--watch"]):
            with self.assertRaises(SystemExit) as caught, \
                    contextlib.redirect_stderr(io.StringIO()):
                cli._parse(argv)
            self.assertEqual(caught.exception.code, 2, argv)

    def test_format(self) -> None:
        state = {"Keyboard": "Voyager", "Layer": 2, "LayerName": "Media", "LayerColor": "#fff",
                 "HeldLayer": 2}
        self.assertEqual(cli.format_state(state, False), "2 Media")
        self.assertEqual(json.loads(cli.format_state(state, True)), {
            "text": "Media", "alt": "2", "tooltip": "Voyager · 2 Media",
            "class": ["layer-2", "held"], "layer": 2, "held": 2, "color": "#fff"})
        self.assertEqual(cli.format_state({}, False), "")
        self.assertEqual(json.loads(cli.format_state({}, True))["class"], ["disconnected"])


@unittest.skipUnless(shutil.which("dbus-daemon"), "dbus-daemon not installed")
class LayerBusTests(unittest.TestCase):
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
        self.app = new_connection(self.address)
        self.client = new_connection(self.address)
        self.service = MockKeyboardService(speed=50, autostart=False)
        self.bus = LayerBus(self.app, PATH)
        self.owner = 0

    def tearDown(self) -> None:
        self.bus.close()
        if self.owner:
            Gio.bus_unown_name(self.owner)
        self.service.shutdown()
        drain(0.05)
        self.app.close_sync(None)
        self.client.close_sync(None)

    def start_app(self, keyboard: bool = True) -> None:
        owned: list[bool] = []
        self.owner = Gio.bus_own_name_on_connection(
            self.app, BASE_APP_ID, Gio.BusNameOwnerFlags.NONE,
            lambda *_a: owned.append(True), None)
        self.assertTrue(spin(lambda: bool(owned)))
        self.bus.attach(self.service)
        if keyboard:
            self.service.simulate_plug()
            self.service.connect_device(self.service.list_devices()[0].id)
            self.assertTrue(spin(lambda: self.service.get_connected_device() is not None))
            self.service.load_layout_async(self.service.get_connected_device(), None,
                                           lambda *_a: None)
            self.assertTrue(spin(lambda: self.service.get_layout() is not None))

    def cli(self, *argv: str) -> tuple[int, str, str]:
        """``vibemapp ARGV`` in a thread (it blocks), while this thread runs the app."""
        out, err, code = io.StringIO(), io.StringIO(), []
        thread = threading.Thread(target=lambda: code.append(
            cli.run(list(argv), self.client, BASE_APP_ID)))
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            thread.start()
            self.assertTrue(spin(lambda: bool(code), timeout=6))
            thread.join()
        return code[0], out.getvalue().strip(), err.getvalue().strip()

    def test_without_app_or_keyboard(self) -> None:
        self.assertEqual(self.cli("--layer"), (1, "", "vibemapp: Vibemapp isn't running"))
        self.start_app(keyboard=False)
        self.assertEqual(self.cli("--layer"), (1, "", "vibemapp: no keyboard is connected"))
        self.assertEqual(self.cli("--layer", "1"),
                         (1, "", "vibemapp: No keyboard is connected"))
        self.assertEqual(self.cli("--hold-layer")[0], 1)
        code, out, _err = self.cli("--layer", "--json")
        self.assertEqual((code, json.loads(out)["text"]), (0, ""))

    def test_read_set_and_cycle(self) -> None:
        self.start_app()
        self.assertEqual(self.cli("--layer"), (0, "0 Base", ""))
        self.assertEqual(self.cli("--layer", "2"), (0, "", ""))
        self.assertEqual(self.service.get_active_layer(), 2)
        last = len(self.service.get_layout().layers) - 1
        self.cli("--layer=0")
        self.cli("--layer", "prev")
        self.assertEqual(self.service.get_active_layer(), last)
        self.cli("--layer", "next")
        self.assertEqual(self.service.get_active_layer(), 0)
        code, _out, err = self.cli("--layer", "99")
        self.assertEqual(code, 1)
        self.assertIn("no layer 99", err)
        self.assertNotIn("GDBus", err)

    def test_hold(self) -> None:
        self.start_app()
        self.cli("--hold-layer", "1")
        self.assertEqual((self.service.get_layer_hold(), self.service.get_active_layer()), (1, 1))
        self.cli("--toggle-hold")
        self.assertIsNone(self.service.get_layer_hold())
        self.cli("--toggle-hold", "2")
        self.assertEqual(self.service.get_layer_hold(), 2)
        self.cli("--layer", "next")                        # the hold moves along
        self.assertEqual(self.service.get_layer_hold(), 3)
        self.assertEqual(self.cli("--release-layer")[0], 0)
        self.assertIsNone(self.service.get_layer_hold())
        self.cli("--hold-layer")                           # the active one
        self.assertEqual(self.service.get_layer_hold(), self.service.get_active_layer())

    def test_properties_changed_only_carries_changes(self) -> None:
        self.start_app()
        drain(0.05)
        seen: list[dict] = []
        self.client.signal_subscribe(
            None, "org.freedesktop.DBus.Properties", "PropertiesChanged", PATH, None,
            Gio.DBusSignalFlags.NONE, lambda *a: seen.append(a[5].unpack()[1]))
        self.service.hold_layer(1)
        self.assertTrue(spin(lambda: any("HeldLayer" in s for s in seen)
                             and any("Layer" in s for s in seen)))
        self.assertFalse(any("LayerNames" in s or "Keyboard" in s for s in seen))
        seen.clear()
        self.bus.detach()
        self.assertTrue(spin(lambda: bool(seen)))
        self.assertEqual((seen[0]["Layer"], seen[0]["HeldLayer"], seen[0]["LayerNames"]),
                         (NONE, NONE, []))

    def test_watch_through_the_real_entry_point(self) -> None:
        env = {**os.environ, "PYTHONPATH": SRC, "DBUS_SESSION_BUS_ADDRESS": self.address}
        env.pop("VIBEMAPP_DEVEL", None)
        process = subprocess.Popen([sys.executable, "-m", "vibemapp", "--layer", "--watch"],
                                   env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True)
        lines: list[str] = []
        reader = threading.Thread(
            target=lambda: [lines.append(line.rstrip("\n")) for line in process.stdout])
        reader.start()
        try:
            self.assertTrue(spin(lambda: lines == [""], timeout=8), lines)      # not running
            self.start_app()
            self.assertTrue(spin(lambda: lines[-1] == "0 Base", timeout=5), lines)
            self.service.request_layer(1)
            self.assertTrue(spin(lambda: lines[-1].startswith("1 "), timeout=5), lines)
            Gio.bus_unown_name(self.owner)
            self.owner = 0
            self.assertTrue(spin(lambda: lines[-1] == "", timeout=5), lines)
        finally:
            process.terminate()
            process.wait(timeout=5)
            reader.join(timeout=5)
            process.stdout.close()

    def test_introspection_names(self) -> None:
        """Scripts depend on these."""
        self.start_app(keyboard=False)
        result: list = []
        self.client.call(BASE_APP_ID, PATH, "org.freedesktop.DBus.Introspectable", "Introspect",
                         None, None, Gio.DBusCallFlags.NONE, 2000, None,
                         lambda c, r: result.append(c.call_finish(r).unpack()[0]))
        self.assertTrue(spin(lambda: bool(result)))
        info = Gio.DBusNodeInfo.new_for_xml(result[0]).lookup_interface(INTERFACE)
        self.assertEqual({m.name for m in info.methods},
                         {"SetLayer", "CycleLayer", "HoldLayer", "ReleaseLayer"})
        self.assertEqual({p.name for p in info.properties},
                         {"Keyboard", "Layer", "LayerName", "LayerColor", "LayerNames",
                          "HeldLayer"})


if __name__ == "__main__":
    unittest.main()
