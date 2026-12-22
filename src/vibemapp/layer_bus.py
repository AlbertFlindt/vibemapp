"""The active layer on the session bus, for status bars and scripts (SPEC 4.9). No GTK.

Interface ``io.github.albertflindt.Vibemapp.Layers`` at the application's object
path (dev runs: their own bus name and path, the same interface). ``cli.py`` is the
command-line client. Changes are additive: scripts depend on the names here.
"""

from __future__ import annotations

import logging

from gi.repository import Gio, GLib

from .service import KeyboardService

log = logging.getLogger(__name__)

INTERFACE = "io.github.albertflindt.Vibemapp.Layers"
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"
ERROR_NO_KEYBOARD = f"{INTERFACE}.Error.NoKeyboard"
ERROR_INVALID_LAYER = f"{INTERFACE}.Error.InvalidLayer"
NONE = -1          # Layer without a keyboard, HeldLayer without a hold

XML = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="SetLayer"><arg type="i" name="layer" direction="in"/></method>
    <method name="CycleLayer"><arg type="i" name="step" direction="in"/></method>
    <method name="HoldLayer"><arg type="i" name="layer" direction="in"/></method>
    <method name="ReleaseLayer"/>
    <property name="Keyboard" type="s" access="read"/>
    <property name="Layer" type="i" access="read"/>
    <property name="LayerName" type="s" access="read"/>
    <property name="LayerColor" type="s" access="read"/>
    <property name="LayerNames" type="as" access="read"/>
    <property name="HeldLayer" type="i" access="read"/>
  </interface>
</node>
"""
_INFO = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
_TYPES = {prop.name: prop.signature for prop in _INFO.properties}


def object_path(app_id: str) -> str:
    """The path GApplication uses for ``app_id``."""
    return "/" + app_id.replace(".", "/").replace("-", "_")


class LayerError(Exception):
    def __init__(self, name: str, message: str) -> None:
        super().__init__(message)
        self.name = name


class LayerBus:
    """Exports a ``KeyboardService``'s layer. Made before the service exists, so the
    object is there as soon as the app owns its bus name; ``attach`` fills it in."""

    def __init__(self, connection: Gio.DBusConnection, path: str) -> None:
        self._connection = connection
        self._path = path
        self._service: KeyboardService | None = None
        self._handlers: list[int] = []
        self._sent = self.properties()
        self._registration = connection.register_object(
            path, _INFO, self._on_call, self._on_get, None)

    def attach(self, service: KeyboardService) -> None:
        self._service = service
        self._handlers = [service.connect(name, lambda *_a: self._changed()) for name in (
            "connected", "disconnected", "layout-loaded", "layer-changed", "layer-hold-changed")]
        self._changed()

    def detach(self) -> None:
        """The app is closing: report no keyboard and let go of the service."""
        if self._service is not None:
            for handler in self._handlers:
                self._service.disconnect(handler)
            self._handlers = []
            self._service = None
            self._changed()

    def close(self) -> None:
        self.detach()
        if self._registration:
            self._connection.unregister_object(self._registration)
            self._registration = 0

    # --- state -----------------------------------------------------------

    def properties(self) -> dict[str, object]:
        service = self._service
        device = service.get_connected_device() if service is not None else None
        if service is None or device is None or not device.oryx_available:
            return {"Keyboard": "", "Layer": NONE, "LayerName": "", "LayerColor": "",
                    "LayerNames": [], "HeldLayer": NONE}
        layout = service.get_layout()
        layers = layout.layers if layout is not None else ()
        index = service.get_active_layer()
        layer = layers[index] if 0 <= index < len(layers) else None
        held = service.get_layer_hold()
        return {
            "Keyboard": device.name,
            "Layer": index,
            "LayerName": (layer.title if layer is not None else "") or f"Layer {index}",
            "LayerColor": (layer.color if layer is not None else None) or "",
            "LayerNames": [entry.title for entry in layers],
            "HeldLayer": NONE if held is None else held,
        }

    def _changed(self) -> None:
        now = self.properties()
        changed = {name: GLib.Variant(_TYPES[name], value) for name, value in now.items()
                   if value != self._sent[name]}
        if not changed:
            return
        self._sent = now
        try:
            self._connection.emit_signal(
                None, self._path, PROPERTIES_INTERFACE, "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", (INTERFACE, changed, [])))
        except GLib.Error as exc:       # the bus went away
            log.debug("Couldn't announce the layer: %s", exc.message)

    def _on_get(self, _connection: object, _sender: str, _path: str, _interface: str,
                name: str) -> GLib.Variant:
        return GLib.Variant(_TYPES[name], self.properties()[name])

    # --- methods ---------------------------------------------------------

    def _on_call(self, _connection: object, _sender: str, _path: str, _interface: str,
                 method: str, parameters: GLib.Variant,
                 invocation: Gio.DBusMethodInvocation) -> None:
        try:
            self._call(method, *parameters.unpack())
        except LayerError as exc:
            invocation.return_dbus_error(exc.name, str(exc))
            return
        except Exception as exc:  # noqa: BLE001 — always answer the caller
            log.exception("%s failed", method)
            invocation.return_dbus_error("org.freedesktop.DBus.Error.Failed", str(exc))
            return
        invocation.return_value(None)

    def _call(self, method: str, *args: int) -> None:
        service = self._service
        state = self.properties()
        if service is None or state["Layer"] == NONE:
            raise LayerError(ERROR_NO_KEYBOARD, "No keyboard is connected")
        if method == "ReleaseLayer":
            service.hold_layer(None)
            return
        count = len(state["LayerNames"])                    # type: ignore[arg-type]
        if not count:
            raise LayerError(ERROR_NO_KEYBOARD, "The keyboard's layout isn't loaded yet")
        (value,) = args
        if method == "CycleLayer":
            service.request_layer((service.get_active_layer() + value) % count)
            return
        if not 0 <= value < count:
            raise LayerError(ERROR_INVALID_LAYER,
                             f"There is no layer {value}: the layout has layers 0 to {count - 1}")
        if method == "HoldLayer":
            service.hold_layer(value)
        else:
            service.request_layer(value)


__all__ = ["ERROR_INVALID_LAYER", "ERROR_NO_KEYBOARD", "INTERFACE", "NONE", "LayerBus",
           "object_path"]
