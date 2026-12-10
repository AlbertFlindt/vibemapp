"""End-to-end check of the niri and wlroots focus sources against real compositors.

Not part of the unit tests (it starts compositors, ~10 s). Run it by hand after
changing ``backend/focus/niri.py`` or ``backend/focus/wlr.py``:

    PYTHONPATH=src python3 tests/backend/wayland_nested.py [sway] [labwc] [niri]

Each runs headless on a private runtime dir: Sway and labwc with the wlroots
headless backend, niri as a nested window inside a headless Sway (niri has no
headless backend). Needs ``sway`` (all three), ``labwc``, ``niri`` and
``python-pywayland``. Two GTK windows with their own app IDs are opened, then
the watcher's initial focus, focus moves (made with ``swaymsg``/``niri msg``,
only in the test compositor), a title change, the window list, the pid (niri)
and the output name are checked. Exits 0 on success.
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

ONE, TWO = "org.vibemapp.TestOne", "org.vibemapp.TestTwo"


def inner(kind: str) -> int:
    """Runs with WAYLAND_DISPLAY (and NIRI_SOCKET) pointing at the test compositor."""
    import vibemapp._preload  # noqa: F401
    from gi.repository import GLib

    from vibemapp.backend.focus import NiriFocusWatcher, WlrFocusWatcher, create_focus_watcher

    w = create_focus_watcher()
    expected = NiriFocusWatcher if kind == "niri" else WlrFocusWatcher
    if not isinstance(w, expected):
        print(f"FAIL picked {type(w).__name__}, not {expected.__name__}", flush=True)
        return 1
    events: list[tuple] = []
    w.connect("focus-changed", lambda _w, c, t: events.append(("focus", c, t, w.current_pid())))
    w.connect("monitor-changed", lambda _w, m: events.append(("monitor", m)))
    w.connect("availability-changed", lambda _w, a: events.append(("available", a)))
    ctx = GLib.MainContext.default()

    def spin(seconds: float, until=lambda: False) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            ctx.iteration(False)
            time.sleep(0.01)

    failures: list[str] = []

    def check(name: str, ok: bool) -> None:
        print(("ok   " if ok else "FAIL ") + f"{kind}: {name}", flush=True)
        if not ok:
            failures.append(name)

    def focus(app_id: str) -> None:
        if kind == "niri":
            import json
            windows = json.loads(subprocess.check_output(["niri", "msg", "-j", "windows"]))
            wid = next(x["id"] for x in windows if x["app_id"] == app_id)
            subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(wid)], check=True)
        else:
            subprocess.run(["swaymsg", "-q", f'[app_id="{app_id}"] focus'], check=True)

    one = subprocess.Popen([sys.executable, "-c", CLIENT, ONE, "One"])
    spin(3)
    w.start()
    spin(5, lambda: w.current() == (ONE, "One"))
    check("available after start", w.available())
    check("initial focus", w.current() == (ONE, "One"))
    if kind == "niri":
        check("pid of the focused window", w.current_pid() == one.pid)
    else:
        check("no pid", w.current_pid() is None)
    check("output name", bool(w.current_monitor()))

    two = subprocess.Popen([sys.executable, "-c", CLIENT, TWO, "Two", "1500", "Two renamed"])
    spin(5, lambda: w.current() == (TWO, "Two"))
    check("new window takes focus", w.current() == (TWO, "Two"))
    spin(4, lambda: w.current() == (TWO, "Two renamed"))
    check("title change", w.current() == (TWO, "Two renamed"))
    check("window list, most recent first",
          [a.app_class for a in w.list_running_apps()] == [TWO, ONE])

    if kind != "labwc":      # labwc has no IPC to move focus
        focus(ONE)
        spin(4, lambda: w.current() == (ONE, "One"))
        check("focus moved by the compositor", w.current() == (ONE, "One"))
        check("window list follows focus",
              [a.app_class for a in w.list_running_apps()] == [ONE, TWO])

    two.terminate()
    two.wait()
    spin(4, lambda: [a.app_class for a in w.list_running_apps()] == [ONE])
    check("closed window leaves the list", [a.app_class for a in w.list_running_apps()] == [ONE])
    one.terminate()
    one.wait()
    spin(4, lambda: w.current() == ("", ""))
    check("nothing focused", w.current() == ("", ""))

    w.stop()
    check("stop makes it unavailable", not w.available())
    if failures:
        print("events:", events, flush=True)
    return 1 if failures else 0


SWAY_CONFIG = "output HEADLESS-1 resolution 1280x800\n"
NIRI_CONFIG = "hotkey-overlay { skip-at-startup; }\n"
LABWC_RC = "<labwc_config><core><gap>0</gap></core></labwc_config>\n"

# $1 = kind, then the command to run. Starts the compositor(s), points the
# command at the innermost one and stops everything afterwards.
SCRIPT = r"""
kind=$1; shift
rt=$XDG_RUNTIME_DIR
wait_for() { for i in $(seq 100); do ls $1 >/dev/null 2>&1 && return 0; sleep 0.1; done; return 1; }
if [ "$kind" = labwc ]; then
  labwc -C "$rt/labwc" >"$rt/labwc.log" 2>&1 & pids=$!
  wait_for "$rt/wayland-*.lock" || { cat "$rt/labwc.log"; exit 3; }
  export XDG_CURRENT_DESKTOP=labwc:wlroots
else
  sway -c "$rt/sway.conf" >"$rt/sway.log" 2>&1 & pids=$!
  wait_for "$rt/sway-ipc.*.sock" || { cat "$rt/sway.log"; exit 3; }
  export SWAYSOCK=$(ls "$rt"/sway-ipc.*.sock) XDG_CURRENT_DESKTOP=sway
fi
export WAYLAND_DISPLAY=$(basename "$(ls "$rt"/wayland-*.lock | head -1)" .lock)
if [ "$kind" = niri ]; then
  niri -c "$rt/niri.kdl" >"$rt/niri.log" 2>&1 & pids="$! $pids"
  wait_for "$rt/niri.*.sock" || { cat "$rt/niri.log"; exit 3; }
  export NIRI_SOCKET=$(ls "$rt"/niri.*.sock) XDG_CURRENT_DESKTOP=niri
  export WAYLAND_DISPLAY=$(basename "$(ls "$rt"/wayland-*.lock | grep -v "/$WAYLAND_DISPLAY.lock")" .lock)
  unset SWAYSOCK
fi
"$@"; rc=$?
kill $pids; wait 2>/dev/null; exit $rc
"""


def run(kind: str) -> int:
    rt = tempfile.mkdtemp(prefix=f"vibemapp-{kind}-")
    os.chmod(rt, 0o700)
    with open(os.path.join(rt, "sway.conf"), "w") as f:
        f.write(SWAY_CONFIG)
    with open(os.path.join(rt, "niri.kdl"), "w") as f:
        f.write(NIRI_CONFIG)
    os.makedirs(os.path.join(rt, "labwc"))
    with open(os.path.join(rt, "labwc", "rc.xml"), "w") as f:
        f.write(LABWC_RC)
    drop = ("HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY", "WAYLAND_DISPLAY", "SWAYSOCK",
            "NIRI_SOCKET", "KDE_FULL_SESSION", "XDG_CURRENT_DESKTOP")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(XDG_RUNTIME_DIR=rt, GDK_BACKEND="wayland", WLR_BACKENDS="headless",
               WLR_LIBINPUT_NO_DEVICES="1", _VIBEMAPP_NESTED=kind,
               VIBEMAPP_MEMORY_SETTINGS="1", GTK_A11Y="none", NO_AT_BRIDGE="1",
               GDK_DEBUG="no-portals", GTK_USE_PORTAL="0")
    try:
        return subprocess.call(["bash", "-c", SCRIPT, "bash", kind,
                                sys.executable, os.path.abspath(__file__)], env=env)
    finally:
        shutil.rmtree(rt, ignore_errors=True)


def main() -> int:
    if os.environ.get("_VIBEMAPP_NESTED"):
        return inner(os.environ["_VIBEMAPP_NESTED"])
    kinds = sys.argv[1:] or ["sway", "labwc", "niri"]
    needs = {"sway": ["sway"], "labwc": ["labwc"], "niri": ["sway", "niri"]}
    rc = 0
    for kind in kinds:
        missing = [t for t in needs[kind] if not shutil.which(t)]
        if missing:
            print(f"skip {kind}: {', '.join(missing)} not installed", flush=True)
            continue
        rc |= run(kind)
    print("FAILED" if rc else "PASSED", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
