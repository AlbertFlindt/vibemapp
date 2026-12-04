"""KDE Plasma focus source: a KWin script that reports to us over D-Bus.

KWin has no focus event stream a client can subscribe to, but its scripts see
``workspace.windowActivated``. On start we write a small JS script, load it
through ``org.kde.KWin /Scripting`` (``loadScript`` + ``start``) and export
``KWIN_IFACE`` at ``KWIN_PATH`` on our own session-bus connection. The script
calls ``Event(json)`` on our *unique* bus name, so an installed and a dev
instance each get their own script (plugin names differ by app ID).

Events (one JSON object per call):

* ``{"type": "focus", "class", "title", "pid", "output"}``: the active window
  changed (``class`` ``""`` = nothing focused). Sent once when the script starts.
* ``{"type": "title", "title"}``: the active window's caption changed.
* ``{"type": "output", "output"}``: the active window moved to another monitor.
* ``{"type": "windows", "windows": [{"class", "title"}]}``: the window list,
  topmost first, sent on start and whenever windows come or go.

The class is KWin's ``resourceClass``: the Wayland app ID (what Hyprland calls
the class) or the X11 ``WM_CLASS`` class, lower-cased by KWin. Calls not sent
by the owner of ``org.kde.KWin`` are ignored. Vibemapp only loads and unloads
its own script; it never changes windows.
"""

from __future__ import annotations

import json
import logging
import os
import re

from gi.repository import Gio, GLib

from ...appid import is_devel
from ...models import RunningApp
from .base import FocusWatcher

log = logging.getLogger(__name__)

KWIN_NAME = "org.kde.KWin"
SCRIPTING_PATH = "/Scripting"
SCRIPTING_IFACE = "org.kde.kwin.Scripting"
KWIN_PATH = "/io/github/albertflindt/Vibemapp/KWinFocus"
KWIN_IFACE = "io.github.albertflindt.Vibemapp.KWinFocus"

_INTROSPECTION = f"""
<node>
  <interface name="{KWIN_IFACE}">
    <method name="Event"><arg type="s" name="json" direction="in"/></method>
  </interface>
</node>
"""

# Works on Plasma 6 (window* API, Output objects) and Plasma 5 (client* API,
# screen numbers). Plain ES5 on purpose: KWin's JS engine varies by version.
SCRIPT_TEMPLATE = r"""// Written by Vibemapp; reports the active window to it over D-Bus.
var SERVICE = "@SERVICE@";
var PATH = "@PATH@";
var IFACE = "@IFACE@";

function send(obj) {
    callDBus(SERVICE, PATH, IFACE, "Event", JSON.stringify(obj));
}
function outputName(w) {
    var o = w ? w.output : workspace.activeScreen;
    if (o && typeof o === "object" && o.name !== undefined) return String(o.name);
    if (w && w.screen !== undefined) return String(w.screen);
    return "";
}
function windowClass(w) { return w ? String(w.resourceClass || "") : ""; }
function caption(w) { return w ? String(w.caption || "") : ""; }
function windows() {
    if (workspace.stackingOrder) return workspace.stackingOrder;
    return workspace.windowList ? workspace.windowList() : workspace.clientList();
}
function relevant(w) {
    return w && w.normalWindow !== false && !w.specialWindow && !w.skipTaskbar
        && windowClass(w) !== "";
}
function sendWindows(removed) {
    // windowRemoved fires while the window is still in the stacking order.
    var all = windows();
    var list = [];
    for (var i = all.length - 1; i >= 0; i--) {
        if (all[i] !== removed && relevant(all[i])) list.push({"class": windowClass(all[i]), "title": caption(all[i])});
    }
    send({"type": "windows", "windows": list});
}

var current = null;
function onCaption() { if (current) send({"type": "title", "title": caption(current)}); }
function onOutput() { if (current) send({"type": "output", "output": outputName(current)}); }
function unhook(w) {
    try { w.captionChanged.disconnect(onCaption); } catch (e) {}
    try { (w.outputChanged || w.screenChanged).disconnect(onOutput); } catch (e) {}
}
function activated(w) {
    if (current) unhook(current);
    current = w || null;
    if (current) {
        current.captionChanged.connect(onCaption);
        var moved = current.outputChanged || current.screenChanged;
        if (moved) moved.connect(onOutput);
    }
    send({"type": "focus", "class": windowClass(current), "title": caption(current),
          "pid": current ? (current.pid || 0) : 0, "output": outputName(current)});
}

(workspace.windowActivated || workspace.clientActivated).connect(activated);
(workspace.windowAdded || workspace.clientAdded).connect(function () { sendWindows(null); });
(workspace.windowRemoved || workspace.clientRemoved).connect(sendWindows);
activated(workspace.activeWindow || workspace.activeClient);
sendWindows(null);
"""


def render_script(service: str) -> str:
    """The KWin script, calling ``Event`` on bus name ``service``."""
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", service):
        raise ValueError(f"not a bus name: {service!r}")
    return (SCRIPT_TEMPLATE.replace("@SERVICE@", service)
            .replace("@PATH@", KWIN_PATH).replace("@IFACE@", KWIN_IFACE))


def plugin_name(devel: bool | None = None) -> str:
    """KWin plugin name for our script; the dev app ID gets its own."""
    devel = is_devel() if devel is None else devel
    return "vibemapp-focus-devel" if devel else "vibemapp-focus"


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _pid(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if value > 0 and value == int(value) else None


def parse_event(text: str) -> dict | None:
    """Validate one ``Event`` payload; None if it isn't one we know."""
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    kind = obj.get("type")
    if kind == "focus":
        return {"type": kind, "class": _str(obj.get("class")), "title": _str(obj.get("title")),
                "pid": _pid(obj.get("pid")), "output": _str(obj.get("output"))}
    if kind == "title":
        return {"type": kind, "title": _str(obj.get("title"))}
    if kind == "output":
        return {"type": kind, "output": _str(obj.get("output"))}
    if kind == "windows":
        items = obj.get("windows")
        if not isinstance(items, list):
            return None
        seen: dict[str, RunningApp] = {}
        for w in items:
            if isinstance(w, dict) and _str(w.get("class")) and w["class"] not in seen:
                seen[w["class"]] = RunningApp(app_class=w["class"], title=_str(w.get("title")))
        return {"type": kind, "windows": list(seen.values())}
    return None


class KWinFocusWatcher(FocusWatcher):
    __gtype_name__ = "KmlKWinFocusWatcher"

    CALL_TIMEOUT_MS = 2000

    def __init__(self, bus: Gio.DBusConnection | None = None,
                 script_dir: str | None = None, plugin: str | None = None) -> None:
        super().__init__()
        self._bus = bus
        self._script_dir = script_dir or os.path.join(
            os.environ.get("XDG_RUNTIME_DIR") or GLib.get_user_runtime_dir(), "vibemapp")
        self._plugin = plugin or plugin_name()
        self._script_path: str | None = None
        self._reg_id = 0
        self._watch_id = 0
        self._kwin_owner: str | None = None
        self._cancellable: Gio.Cancellable | None = None
        self._available = False
        self._started = False
        self._current: tuple[str, str] | None = None
        self._pid: int | None = None
        self._monitor: str | None = None
        self._windows: list[RunningApp] = []

    # -- public --

    def available(self) -> bool:
        return self._available

    def current(self) -> tuple[str, str] | None:
        return self._current

    def current_monitor(self) -> str | None:
        return self._monitor

    def current_pid(self) -> int | None:
        return self._pid

    def list_running_apps(self) -> list[RunningApp]:
        return list(self._windows)

    @property
    def script_path(self) -> str | None:
        return self._script_path

    def start(self) -> None:
        if self._started:
            return
        try:
            if self._bus is None:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            node = Gio.DBusNodeInfo.new_for_xml(_INTROSPECTION)
            self._reg_id = self._bus.register_object(
                KWIN_PATH, node.interfaces[0], self._on_method_call, None, None)
        except GLib.Error as exc:
            log.warning("KWin focus source unavailable: %s", exc.message)
            return
        self._started = True
        self._watch_id = Gio.bus_watch_name_on_connection(
            self._bus, KWIN_NAME, Gio.BusNameWatcherFlags.NONE,
            self._on_kwin_appeared, self._on_kwin_vanished)

    def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        if self._cancellable is not None:
            self._cancellable.cancel()
            self._cancellable = None
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0
        if self._kwin_owner:
            self._unload_now()
        if self._reg_id:
            self._bus.unregister_object(self._reg_id)
            self._reg_id = 0
        self._remove_script()
        self._kwin_owner = None
        self._set_available(False)

    # -- KWin --

    def _on_kwin_appeared(self, _bus, _name: str, owner: str) -> None:
        self._kwin_owner = owner
        try:
            os.makedirs(self._script_dir, mode=0o700, exist_ok=True)
            path = os.path.join(self._script_dir, f"{self._plugin}.js")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(render_script(self._bus.get_unique_name()))
            os.replace(tmp, path)
            self._script_path = path
        except (OSError, ValueError) as exc:
            log.warning("Couldn't write the KWin script: %s", exc)
            return
        if self._cancellable is not None:
            self._cancellable.cancel()
        self._cancellable = Gio.Cancellable()
        # Unload a copy left by an earlier run (crash, KWin kept running), then load.
        self._call("unloadScript", GLib.Variant("(s)", (self._plugin,)), self._on_unloaded)

    def _on_unloaded(self, _result: GLib.Variant | None) -> None:
        self._call("loadScript", GLib.Variant("(ss)", (self._script_path, self._plugin)),
                   self._on_loaded)

    def _on_loaded(self, result: GLib.Variant | None) -> None:
        script_id = result.unpack()[0] if result is not None else -1
        if script_id < 0:
            log.warning("KWin refused the focus script (%s)", self._script_path)
            return
        # Availability follows the script's first report, not the load.
        self._call("start", None, lambda _r: None)

    def _on_kwin_vanished(self, _bus, _name: str) -> None:
        if self._kwin_owner:
            log.info("KWin left the session bus; waiting for it")
        self._kwin_owner = None
        self._set_available(False)

    def _call(self, method: str, params: GLib.Variant | None, done) -> None:
        cancellable = self._cancellable

        def finish(bus: Gio.DBusConnection, res: Gio.AsyncResult) -> None:
            try:
                result = bus.call_finish(res)
            except GLib.Error as exc:
                if exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    return
                log.warning("KWin %s failed: %s", method, exc.message)
                result = None
            if cancellable is self._cancellable and self._started:
                done(result)

        self._bus.call(KWIN_NAME, SCRIPTING_PATH, SCRIPTING_IFACE, method, params, None,
                       Gio.DBusCallFlags.NO_AUTO_START, self.CALL_TIMEOUT_MS,
                       cancellable, finish)

    def _unload_now(self) -> None:
        """Unload without waiting for a reply, but flushed: this runs on quit."""
        msg = Gio.DBusMessage.new_method_call(KWIN_NAME, SCRIPTING_PATH, SCRIPTING_IFACE,
                                              "unloadScript")
        msg.set_body(GLib.Variant("(s)", (self._plugin,)))
        msg.set_flags(Gio.DBusMessageFlags.NO_REPLY_EXPECTED
                      | Gio.DBusMessageFlags.NO_AUTO_START)
        try:
            self._bus.send_message(msg, Gio.DBusSendMessageFlags.NONE)
            self._bus.flush_sync(None)
        except GLib.Error as exc:
            log.debug("KWin unloadScript failed: %s", exc.message)

    def _remove_script(self) -> None:
        if self._script_path:
            try:
                os.unlink(self._script_path)
            except OSError:
                pass
            self._script_path = None

    # -- events --

    def _on_method_call(self, _bus, sender: str, _path: str, _iface: str, method: str,
                        params: GLib.Variant, invocation: Gio.DBusMethodInvocation) -> None:
        if method != "Event" or sender != self._kwin_owner:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied",
                                         "Only KWin may report focus")
            return
        invocation.return_value(None)
        self.handle_event(params.unpack()[0])

    def handle_event(self, text: str) -> None:
        event = parse_event(text)
        if event is None:
            log.debug("Ignoring KWin event %r", text[:200])
            return
        self._set_available(True)
        kind = event["type"]
        if kind == "focus":
            if event["output"]:
                self._set_monitor(event["output"])
            self._set_focus(event["class"], event["title"], event["pid"])
        elif kind == "title":
            if self._current and self._current[0]:
                self._set_focus(self._current[0], event["title"], self._pid)
        elif kind == "output":
            if event["output"]:
                self._set_monitor(event["output"])
        elif kind == "windows":
            self._windows = event["windows"]

    def _set_available(self, value: bool) -> None:
        if value != self._available:
            self._available = value
            self.emit("availability-changed", value)

    def _set_monitor(self, monitor: str) -> None:
        if monitor != self._monitor:
            self._monitor = monitor
            self.emit("monitor-changed", monitor)

    def _set_focus(self, app_class: str, title: str, pid: int | None) -> None:
        value = (app_class, title)
        if value == self._current and pid == self._pid:
            return
        self._pid = pid
        self._current = value
        self.emit("focus-changed", app_class, title)
