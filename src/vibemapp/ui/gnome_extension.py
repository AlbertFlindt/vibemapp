"""State of Vibemapp's GNOME Shell extension, for the Smart Layers banner.

Asks GNOME Shell (``org.gnome.Shell.Extensions``) about our extension and
follows ``ExtensionStateChanged``. Only used on GNOME; the focus events
themselves go through the service (``backend/focus/gnome.py``).
"""

from __future__ import annotations

import logging

from gi.repository import Gio, GLib, GObject

from ..backend.focus.gnome import EXTENSION_UUID

log = logging.getLogger(__name__)

SHELL_NAME = "org.gnome.Shell"
SHELL_PATH = "/org/gnome/Shell"
EXTENSIONS_IFACE = "org.gnome.Shell.Extensions"

# GNOME Shell's ExtensionState values that mean it failed to load.
_ERROR_STATES = {3, 4}          # ERROR, OUT_OF_DATE

MISSING = "missing"             # GNOME Shell doesn't know it (not installed, or not rescanned)
DISABLED = "disabled"
ENABLED = "enabled"
FAILED = "failed"
UNKNOWN = "unknown"             # GNOME Shell isn't reachable


def state_from_info(info: dict) -> str:
    """Our state for a ``GetExtensionInfo`` reply (``{}`` when unknown)."""
    if not info:
        return MISSING
    if int(info.get("state", 0)) in _ERROR_STATES:
        return FAILED
    return ENABLED if info.get("enabled") else DISABLED


class GnomeExtension(GObject.Object):
    """Our extension's state; ``changed`` fires when it may have changed."""

    __gtype_name__ = "KmlGnomeExtension"
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        super().__init__()
        self._bus = bus
        self._signal_id = 0
        try:
            if self._bus is None:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._signal_id = self._bus.signal_subscribe(
                SHELL_NAME, EXTENSIONS_IFACE, "ExtensionStateChanged", SHELL_PATH,
                EXTENSION_UUID, Gio.DBusSignalFlags.NONE,
                lambda *_a: self.emit("changed"))
        except GLib.Error as exc:
            log.debug("No session bus: %s", exc.message)

    def _call(self, method: str) -> GLib.Variant | None:
        if self._bus is None:
            return None
        try:
            return self._bus.call_sync(SHELL_NAME, SHELL_PATH, EXTENSIONS_IFACE, method,
                                       GLib.Variant("(s)", (EXTENSION_UUID,)), None,
                                       Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
        except GLib.Error as exc:
            log.debug("GNOME Shell %s failed: %s", method, exc.message)
            return None

    def state(self) -> str:
        reply = self._call("GetExtensionInfo")
        return UNKNOWN if reply is None else state_from_info(reply.unpack()[0])

    def enable(self) -> bool:
        """Ask GNOME Shell to enable it; True if it says it did."""
        reply = self._call("EnableExtension")
        return bool(reply is not None and reply.unpack()[0])

    def close(self) -> None:
        if self._signal_id and self._bus is not None:
            self._bus.signal_unsubscribe(self._signal_id)
            self._signal_id = 0
