"""GNOME focus source: the Vibemapp GNOME Shell extension.

Mutter tells clients nothing about other windows, so the focused window comes
from our extension (``data/gnome-shell/vibemapp@albertflindt.github.io``),
which exports ``SHELL_IFACE`` at ``SHELL_PATH`` on GNOME Shell's own bus
connection and emits ``Event(json)`` signals (``events.py``). On start, and
whenever ``org.gnome.Shell`` appears, we call ``Hello()`` so it sends the
current focus and window list. If the extension isn't enabled the call fails
and we stay unavailable; enabling it later sends the state by itself. Its
``disable()`` (also on screen lock) sends ``{"type": "bye"}``.

The class is ``Meta.Window.get_wm_class()``: the Wayland app ID, or the X11
``WM_CLASS`` class as is. Signals from anyone but ``org.gnome.Shell``'s owner
are ignored. There's no monitor: Mutter has no layer-shell, so no overlay.
"""

from __future__ import annotations

import logging

from gi.repository import Gio, GLib

from .events import EventFocusWatcher

log = logging.getLogger(__name__)

SHELL_NAME = "org.gnome.Shell"
SHELL_PATH = "/io/github/albertflindt/Vibemapp/Shell"
SHELL_IFACE = "io.github.albertflindt.Vibemapp.Shell"
EXTENSION_UUID = "vibemapp@albertflindt.github.io"


class GnomeFocusWatcher(EventFocusWatcher):
    __gtype_name__ = "KmlGnomeFocusWatcher"
    SOURCE = "GNOME Shell"

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        super().__init__()
        self._bus = bus
        self._started = False
        self._watch_id = 0
        self._signal_id = 0
        self._owner: str | None = None
        self._cancellable: Gio.Cancellable | None = None

    def start(self) -> None:
        if self._started:
            return
        try:
            if self._bus is None:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            log.warning("GNOME focus source unavailable: %s", exc.message)
            return
        self._started = True
        self._signal_id = self._bus.signal_subscribe(
            SHELL_NAME, SHELL_IFACE, "Event", SHELL_PATH, None,
            Gio.DBusSignalFlags.NONE, self._on_signal)
        self._watch_id = Gio.bus_watch_name_on_connection(
            self._bus, SHELL_NAME, Gio.BusNameWatcherFlags.NONE,
            self._on_shell_appeared, self._on_shell_vanished)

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
        if self._signal_id:
            self._bus.signal_unsubscribe(self._signal_id)
            self._signal_id = 0
        self._owner = None
        self._set_available(False)

    def _on_shell_appeared(self, _bus, _name: str, owner: str) -> None:
        self._owner = owner
        if self._cancellable is not None:
            self._cancellable.cancel()
        cancellable = self._cancellable = Gio.Cancellable()

        def done(bus: Gio.DBusConnection, res: Gio.AsyncResult) -> None:
            try:
                bus.call_finish(res)
            except GLib.Error as exc:
                if exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    return
                if cancellable is self._cancellable:
                    log.info("The Vibemapp GNOME Shell extension isn't enabled (%s)",
                             exc.message)

        self._bus.call(SHELL_NAME, SHELL_PATH, SHELL_IFACE, "Hello", None, None,
                       Gio.DBusCallFlags.NO_AUTO_START, 2000, cancellable, done)

    def _on_shell_vanished(self, _bus, _name: str) -> None:
        self._owner = None
        self._set_available(False)

    def _on_signal(self, _bus, sender: str, _path: str, _iface: str, _signal: str,
                   params: GLib.Variant) -> None:
        if not self._started or sender != self._owner:
            return
        self.handle_event(params.unpack()[0])
