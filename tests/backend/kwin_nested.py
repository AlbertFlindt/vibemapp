"""End-to-end check of the KWin focus source against a real, headless KWin.

Not part of the unit tests (it starts a compositor, ~5 s). Run it by hand after
changing ``backend/focus/kwin.py`` (needs ``kwin_wayland`` and ``dbus-run-session``):

    PYTHONPATH=src python3 tests/backend/kwin_nested.py

It starts ``kwin_wayland --virtual`` on a private session bus and runtime dir,
opens two GTK windows with their own app IDs, then checks that the watcher
reports the initial focus, focus moves (made by a helper KWin script), a title
change, the window list, the pid and the output name, and that stopping
unloads the script. Exits 0 on success.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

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

ACTIVATE = r"""
var all = workspace.stackingOrder;
for (var i = 0; i < all.length; i++)
    if (all[i].resourceClass === "@CLASS@") workspace.activeWindow = all[i];
"""


def inner() -> int:
    """Runs inside the private bus with KWin up."""
    import vibemapp._preload  # noqa: F401
    from gi.repository import Gio, GLib

    from vibemapp.backend.focus import KWinFocusWatcher, create_focus_watcher

    rt = os.environ["XDG_RUNTIME_DIR"]
    w = create_focus_watcher()
    assert isinstance(w, KWinFocusWatcher), type(w)
    events: list[tuple] = []
    w.connect("focus-changed", lambda _w, c, t: events.append(("focus", c, t, w.current_pid())))
    w.connect("monitor-changed", lambda _w, m: events.append(("monitor", m)))
    w.connect("availability-changed", lambda _w, a: events.append(("available", a)))
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    ctx = GLib.MainContext.default()

    def spin(seconds: float, until=lambda: False) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            ctx.iteration(False)
            time.sleep(0.01)

    def scripting(method: str, sig: str | None, *args):
        return bus.call_sync("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", method,
                             GLib.Variant(sig, args) if sig else None, None,
                             Gio.DBusCallFlags.NONE, 2000, None).unpack()

    def activate(app_class: str) -> None:
        path = os.path.join(rt, "activate.js")
        with open(path, "w") as f:
            f.write(ACTIVATE.replace("@CLASS@", app_class))
        scripting("unloadScript", "(s)", "vibemapp-test-activate")
        scripting("loadScript", "(ss)", path, "vibemapp-test-activate")
        scripting("start", None)

    failures: list[str] = []

    def check(name: str, ok: bool) -> None:
        print(("ok   " if ok else "FAIL ") + name, flush=True)
        if not ok:
            failures.append(name)

    one = subprocess.Popen([sys.executable, "-c", CLIENT, "org.vibemapp.TestOne", "One"])
    spin(3, lambda: False)
    w.start()
    spin(5, lambda: any(e[0] == "focus" for e in events))
    check("available after start", w.available())
    check("initial focus", w.current() == ("org.vibemapp.TestOne", "One"))
    check("pid of the focused window", w.current_pid() == one.pid)
    check("output name", bool(w.current_monitor()))

    two = subprocess.Popen([sys.executable, "-c", CLIENT, "org.vibemapp.TestTwo", "Two",
                            "1500", "Two renamed"])
    spin(5, lambda: w.current() == ("org.vibemapp.TestTwo", "Two"))
    check("new window takes focus", w.current() == ("org.vibemapp.TestTwo", "Two"))
    spin(4, lambda: w.current() == ("org.vibemapp.TestTwo", "Two renamed"))
    check("title change", w.current() == ("org.vibemapp.TestTwo", "Two renamed"))
    check("window list, topmost first",
          [a.app_class for a in w.list_running_apps()]
          == ["org.vibemapp.TestTwo", "org.vibemapp.TestOne"])

    activate("org.vibemapp.TestOne")
    spin(4, lambda: w.current() == ("org.vibemapp.TestOne", "One"))
    check("focus moved by KWin", w.current() == ("org.vibemapp.TestOne", "One"))

    one.terminate()
    one.wait()
    spin(4, lambda: [a.app_class for a in w.list_running_apps()] == ["org.vibemapp.TestTwo"])
    check("closed window leaves the list",
          [a.app_class for a in w.list_running_apps()] == ["org.vibemapp.TestTwo"])

    forged = False
    try:
        bus.call_sync(bus.get_unique_name(), "/io/github/albertflindt/Vibemapp/KWinFocus",
                      "io.github.albertflindt.Vibemapp.KWinFocus", "Event",
                      GLib.Variant("(s)", ('{"type":"focus","class":"evil"}',)), None,
                      Gio.DBusCallFlags.NONE, 1000, None)
        forged = True
    except GLib.Error:
        pass
    check("events from anyone but KWin are refused", not forged and w.current()[0] != "evil")

    w.stop()
    check("stop unloads the script", scripting("isScriptLoaded", "(s)", "vibemapp-focus") == (False,))
    two.terminate()
    two.wait()
    if failures:
        print("events:", events, flush=True)
    print("FAILED" if failures else "PASSED", flush=True)
    return 1 if failures else 0


def main() -> int:
    if os.environ.get("_VIBEMAPP_KWIN_NESTED") == "1":
        return inner()
    for tool in ("kwin_wayland", "dbus-run-session"):
        if not shutil.which(tool):
            print(f"{tool} not installed", file=sys.stderr)
            return 2
    rt = tempfile.mkdtemp(prefix="vibemapp-kwin-")
    os.chmod(rt, 0o700)
    env = {k: v for k, v in os.environ.items()
           if k not in ("HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY", "WAYLAND_DISPLAY",
                        "DBUS_SESSION_BUS_ADDRESS")}
    env.update(XDG_RUNTIME_DIR=rt, XDG_CURRENT_DESKTOP="KDE", GDK_BACKEND="wayland",
               _VIBEMAPP_KWIN_NESTED="1", VIBEMAPP_MEMORY_SETTINGS="1",
               GTK_A11Y="none", NO_AT_BRIDGE="1", GDK_DEBUG="no-portals", GTK_USE_PORTAL="0")
    script = (
        'kwin_wayland --virtual --no-lockscreen --socket wl-vibemapp --width 1280 --height 800 '
        '>"$XDG_RUNTIME_DIR/kwin.log" 2>&1 & kwin=$!\n'
        'for i in $(seq 100); do [ -S "$XDG_RUNTIME_DIR/wl-vibemapp" ] && '
        'busctl --user status org.kde.KWin >/dev/null 2>&1 && break; sleep 0.1; done\n'
        'WAYLAND_DISPLAY=wl-vibemapp "$@"; rc=$?\n'
        'kill $kwin; wait $kwin 2>/dev/null; exit $rc\n')
    try:
        return subprocess.call(["dbus-run-session", "--", "bash", "-c", script, "bash",
                                sys.executable, os.path.abspath(__file__)], env=env)
    finally:
        shutil.rmtree(rt, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
