"""End-to-end check of the GNOME Shell extension and ``GnomeFocusWatcher``
against a real, headless GNOME Shell.

Not part of the unit tests (it starts GNOME Shell, ~10 s). Run it by hand after
changing the extension or ``backend/focus/gnome.py`` (needs ``gnome-shell`` and
``dbus-run-session``):

    PYTHONPATH=src python3 tests/backend/gnome_nested.py

It starts ``gnome-shell --headless`` on a private session bus with its own
runtime, config and data dirs (GSettings in memory, so your real GNOME settings
are untouched), installs the extension there, starts the watcher before the
extension is enabled, enables it over D-Bus, then opens and closes GTK windows
with their own app IDs and checks focus, title, pid, the window list, refused
forged signals and the ``bye`` on disable. Exits 0 on success.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UUID = "vibemapp@albertflindt.github.io"

HELPER_UUID = "vibemapp-test-helper@albertflindt.github.io"
# Test-only extension: leaves the overview the headless shell starts in, and
# activates a window by app ID (what a click would do).
HELPER_JS = r"""
import Gio from 'gi://Gio';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
const IFACE = `<node><interface name="io.github.albertflindt.Vibemapp.TestHelper">
  <method name="Activate"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>`;
export default class Helper extends Extension {
    enable() {
        Main.overview.hide();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/io/github/albertflindt/Vibemapp/TestHelper');
    }
    disable() { this._dbus.unexport(); }
    Activate(cls) {
        Main.overview.hide();
        for (const a of global.get_window_actors()) {
            if (a.meta_window.get_wm_class() === cls) {
                Main.activateWindow(a.meta_window);
                return true;
            }
        }
        return false;
    }
}
"""

CLIENT = r"""
import sys
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
app = Gtk.Application(application_id=sys.argv[1])
def activate(app):
    win = Gtk.ApplicationWindow(application=app, title=sys.argv[2])
    win.present()
    if len(sys.argv) > 3:
        GLib.timeout_add(int(sys.argv[3]), lambda: win.set_title(sys.argv[4]) or False)
app.connect("activate", activate)
app.run([])
"""


def inner() -> int:
    """Runs inside the private bus with GNOME Shell up."""
    from gi.repository import Gio, GLib

    from vibemapp.backend.focus import GnomeFocusWatcher, create_focus_watcher
    from vibemapp.backend.focus.gnome import SHELL_IFACE, SHELL_PATH

    w = create_focus_watcher()
    assert isinstance(w, GnomeFocusWatcher), type(w)
    events: list[tuple] = []
    w.connect("focus-changed", lambda _w, c, t: events.append(("focus", c, t, w.current_pid())))
    w.connect("availability-changed", lambda _w, a: events.append(("available", a)))
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    ctx = GLib.MainContext.default()

    def spin(seconds: float, until=lambda: False) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            ctx.iteration(False)
            time.sleep(0.01)
        return until()

    def extensions(method: str, *args):
        return bus.call_sync("org.gnome.Shell", "/org/gnome/Shell",
                             "org.gnome.Shell.Extensions", method,
                             GLib.Variant("(s)", args), None, Gio.DBusCallFlags.NONE,
                             5000, None).unpack()

    failures: list[str] = []

    def check(name: str, ok: bool) -> None:
        print(("ok   " if ok else "FAIL ") + name, flush=True)
        if not ok:
            failures.append(name)

    def activate(app_class: str) -> None:
        bus.call_sync("org.gnome.Shell", "/io/github/albertflindt/Vibemapp/TestHelper",
                      "io.github.albertflindt.Vibemapp.TestHelper", "Activate",
                      GLib.Variant("(s)", (app_class,)), None, Gio.DBusCallFlags.NONE,
                      2000, None)

    def classes() -> list[str]:
        return [a.app_class for a in w.list_running_apps()]

    extensions("EnableExtension", HELPER_UUID)
    w.start()
    spin(2)
    check("unavailable while the extension is off", not w.available())
    info = extensions("GetExtensionInfo", UUID)[0]
    check("GNOME Shell found the extension", bool(info))
    extensions("EnableExtension", UUID)
    spin(5, w.available)
    check("available once enabled", w.available())

    one = subprocess.Popen([sys.executable, "-c", CLIENT, "org.vibemapp.TestOne", "One"])
    spin(8, lambda: "org.vibemapp.TestOne" in classes())
    activate("org.vibemapp.TestOne")
    spin(8, lambda: w.current() == ("org.vibemapp.TestOne", "One"))
    check("first window focused", w.current() == ("org.vibemapp.TestOne", "One"))
    check("pid of the focused window", w.current_pid() == one.pid)

    two = subprocess.Popen([sys.executable, "-c", CLIENT, "org.vibemapp.TestTwo", "Two",
                            "2500", "Two renamed"])
    spin(8, lambda: "org.vibemapp.TestTwo" in classes())
    activate("org.vibemapp.TestTwo")
    spin(8, lambda: w.current() == ("org.vibemapp.TestTwo", "Two"))
    check("new window takes focus", w.current() == ("org.vibemapp.TestTwo", "Two"))
    spin(4, lambda: w.current() == ("org.vibemapp.TestTwo", "Two renamed"))
    check("title change", w.current() == ("org.vibemapp.TestTwo", "Two renamed"))
    spin(2, lambda: classes()[:2] == ["org.vibemapp.TestTwo", "org.vibemapp.TestOne"])
    check("window list, most recent first",
          classes()[:2] == ["org.vibemapp.TestTwo", "org.vibemapp.TestOne"])

    two.terminate()
    two.wait()
    spin(3, lambda: "org.vibemapp.TestTwo" not in classes())
    activate("org.vibemapp.TestOne")
    spin(5, lambda: w.current() == ("org.vibemapp.TestOne", "One")
         and "org.vibemapp.TestTwo" not in classes())
    check("focus moves back", w.current() == ("org.vibemapp.TestOne", "One"))
    check("closed window leaves the list", "org.vibemapp.TestTwo" not in classes())

    bus.emit_signal(None, SHELL_PATH, SHELL_IFACE, "Event",
                    GLib.Variant("(s)", ('{"type":"focus","class":"evil"}',)))
    spin(0.5)
    check("signals from anyone but GNOME Shell are ignored", w.current()[0] != "evil")

    w.stop()
    w2 = create_focus_watcher()
    w2.start()
    spin(5, w2.available)
    check("a later start gets the state from Hello()",
          w2.available() and w2.current() == ("org.vibemapp.TestOne", "One"))
    extensions("DisableExtension", UUID)
    spin(5, lambda: not w2.available())
    check("disabling the extension makes it unavailable", not w2.available())
    w2.stop()
    one.terminate()
    one.wait()
    if failures:
        print("events:", events, flush=True)
    print("FAILED" if failures else "PASSED", flush=True)
    return 1 if failures else 0


def main() -> int:
    if os.environ.get("_VIBEMAPP_GNOME_NESTED") == "1":
        return inner()
    for tool in ("gnome-shell", "dbus-run-session"):
        if not shutil.which(tool):
            print(f"{tool} not installed", file=sys.stderr)
            return 2
    rt = tempfile.mkdtemp(prefix="vibemapp-gnome-")
    os.chmod(rt, 0o700)
    data = os.path.join(rt, "data")
    shutil.copytree(os.path.join(ROOT, "data", "gnome-shell", UUID),
                    os.path.join(data, "gnome-shell", "extensions", UUID))
    helper = os.path.join(data, "gnome-shell", "extensions", HELPER_UUID)
    os.makedirs(helper)
    with open(os.path.join(helper, "metadata.json"), "w") as f:
        f.write('{"uuid": "%s", "name": "Vibemapp test helper", "description": "Tests only",'
                ' "shell-version": ["45", "46", "47", "48", "49", "50", "51"]}' % HELPER_UUID)
    with open(os.path.join(helper, "extension.js"), "w") as f:
        f.write(HELPER_JS)
    env = {k: v for k, v in os.environ.items()
           if k not in ("HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY", "WAYLAND_DISPLAY",
                        "DBUS_SESSION_BUS_ADDRESS", "XDG_SESSION_TYPE", "KDE_FULL_SESSION")}
    env.update(XDG_RUNTIME_DIR=rt, XDG_DATA_HOME=data,
               XDG_CONFIG_HOME=os.path.join(rt, "config"),
               XDG_CACHE_HOME=os.path.join(rt, "cache"),
               XDG_STATE_HOME=os.path.join(rt, "state"),
               GSETTINGS_BACKEND="memory", XDG_CURRENT_DESKTOP="GNOME",
               GDK_BACKEND="wayland", GTK_A11Y="none", NO_AT_BRIDGE="1",
               GDK_DEBUG="no-portals", GTK_USE_PORTAL="0",
               _VIBEMAPP_GNOME_NESTED="1", VIBEMAPP_MEMORY_SETTINGS="1")
    script = (
        'gnome-shell --headless --no-x11 --virtual-monitor 1280x800 '
        '--wayland-display wl-vibemapp >"$XDG_RUNTIME_DIR/gnome-shell.log" 2>&1 & shell=$!\n'
        'for i in $(seq 150); do busctl --user call org.gnome.Shell /org/gnome/Shell '
        'org.gnome.Shell.Extensions GetExtensionInfo s x >/dev/null 2>&1 && break; '
        'sleep 0.1; done\n'
        'WAYLAND_DISPLAY=wl-vibemapp "$@"; rc=$?\n'
        'kill $shell; wait $shell 2>/dev/null; exit $rc\n')
    try:
        return subprocess.call(["dbus-run-session", "--", "bash", "-c", script, "bash",
                                sys.executable, os.path.abspath(__file__)], env=env,
                               stderr=subprocess.DEVNULL)
    finally:
        shutil.rmtree(rt, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
