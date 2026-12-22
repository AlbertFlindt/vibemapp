"""``vibemapp --layer`` and friends: read or change the running app's layer (SPEC 4.9).

Handled before GTK is imported and without starting the app, so a status bar or a
compositor bind gets a quick answer. Talks to ``layer_bus`` in the running app.
Output is for scripts and stays the same in every language; so do the messages.
"""

from __future__ import annotations

import json
import sys

OPTIONS = ("--layer", "--hold-layer", "--toggle-hold", "--release-layer")
TIMEOUT_MS = 5000


def wants(argv: list[str]) -> bool:
    """Whether the arguments (without the program name) are for this module."""
    return any(arg.partition("=")[0] in OPTIONS for arg in argv)


def _layer_or_step(text: str) -> str | int:
    return text if text in ("next", "prev") else _index(text)


def _index(text: str) -> int:
    if not text.isascii() or not text.isdecimal():
        from argparse import ArgumentTypeError
        raise ArgumentTypeError(f"{text!r} isn't a layer number")
    return int(text)


def _parse(argv: list[str]):  # -> argparse.Namespace
    import argparse

    parser = argparse.ArgumentParser(
        prog="vibemapp", allow_abbrev=False,
        description="Read or change the keyboard's layer in the running Vibemapp. "
                    "Layers are numbered from 0, as in the app.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--layer", nargs="?", const=True, type=_layer_or_step,
                       metavar="N|next|prev",
                       help="print the active layer, or switch to a layer")
    group.add_argument("--hold-layer", nargs="?", const=True, type=_index, metavar="N",
                       help="switch to layer N (default: stay on the active one) and keep "
                            "Smart Layers from changing it")
    group.add_argument("--toggle-hold", nargs="?", const=True, type=_index, metavar="N",
                       help="like --hold-layer, or release the layer if one is held")
    group.add_argument("--release-layer", action="store_true",
                       help="stop holding, so Smart Layers picks the layer again")
    parser.add_argument("--json", action="store_true",
                        help="with --layer: print JSON that Waybar understands")
    parser.add_argument("--watch", action="store_true",
                        help="with --layer: print a line whenever the layer changes")
    args = parser.parse_args(argv)
    if (args.json or args.watch) and args.layer is not True:
        parser.error("--json and --watch only go with --layer without a value")
    return args


# --- output -------------------------------------------------------------------

def format_state(state: dict, as_json: bool) -> str:
    """One line: ``2 Symbols``, or JSON. An empty line (JSON: empty ``text``, which
    hides a Waybar module) when no keyboard is connected."""
    layer = state.get("Layer", -1)
    held = state.get("HeldLayer", -1)
    name = state.get("LayerName", "")
    connected = layer >= 0
    if not as_json:
        return f"{layer} {name}" if connected else ""
    classes = [f"layer-{layer}"] if connected else ["disconnected"]
    if held >= 0:
        classes.append("held")
    return json.dumps({
        "text": name,
        "alt": str(layer) if connected else "",
        "tooltip": f"{state.get('Keyboard', '')} · {layer} {name}" if connected else "",
        "class": classes,
        "layer": layer if connected else None,
        "held": held if held >= 0 else None,
        "color": state.get("LayerColor") or None,
    }, ensure_ascii=False)


def _fail(message: str) -> int:
    print(f"vibemapp: {message}", file=sys.stderr)
    return 1


# --- the running app ----------------------------------------------------------

def run(argv: list[str], connection=None, name: str | None = None) -> int:
    """Do what ``argv`` asks. Returns the exit status: 1 when the app isn't running,
    has no keyboard or refused the layer."""
    args = _parse(argv)
    from gi.repository import Gio, GLib

    from .appid import application_id
    from .layer_bus import INTERFACE, PROPERTIES_INTERFACE, object_path

    name = name or application_id()
    path = object_path(name)
    try:
        bus = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        return _fail(f"can't reach the session bus: {exc.message}")

    if args.watch:
        return _watch(bus, name, path, args.json)

    def call(interface: str, method: str, parameters: GLib.Variant | None = None):
        return bus.call_sync(name, path, interface, method, parameters, None,
                             Gio.DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, None)

    try:
        (state,) = call(PROPERTIES_INTERFACE, "GetAll",
                        GLib.Variant("(s)", (INTERFACE,))).unpack()
        if args.layer is True:
            if state["Layer"] < 0 and not args.json:
                return _fail("no keyboard is connected")
            print(format_state(state, args.json))
        elif args.layer in ("next", "prev"):
            call(INTERFACE, "CycleLayer",
                 GLib.Variant("(i)", (1 if args.layer == "next" else -1,)))
        elif args.layer is not None:
            call(INTERFACE, "SetLayer", GLib.Variant("(i)", (args.layer,)))
        elif args.release_layer or (args.toggle_hold is not None and state["HeldLayer"] >= 0):
            call(INTERFACE, "ReleaseLayer")
        else:
            layer = args.hold_layer if args.hold_layer is not None else args.toggle_hold
            if layer is True:
                layer = state["Layer"]
                if layer < 0:
                    return _fail("no keyboard is connected")
            call(INTERFACE, "HoldLayer", GLib.Variant("(i)", (layer,)))
    except GLib.Error as exc:
        remote = Gio.DBusError.get_remote_error(exc) or ""
        if remote.startswith(INTERFACE):
            # "GDBus.Error:<name>: <message>"; strip_remote_error() can't change it from Python.
            return _fail(exc.message.partition(f"{remote}: ")[2] or exc.message)
        if remote.endswith((".ServiceUnknown", ".NameHasNoOwner")):
            return _fail("Vibemapp isn't running")
        if remote.endswith((".UnknownMethod", ".UnknownInterface", ".InvalidArgs",
                            ".UnknownObject")):
            return _fail("the running Vibemapp is an older version; restart it")
        return _fail(exc.message)
    return 0


def _watch(bus, name: str, path: str, as_json: bool) -> int:
    """Print the state now and at every change until interrupted. Survives the app
    quitting (as no keyboard) and starting again."""
    from gi.repository import Gio, GLib

    from .layer_bus import INTERFACE, PROPERTIES_INTERFACE

    loop = GLib.MainLoop()
    state: dict = {}
    printed: list[str] = []

    def show() -> None:
        line = format_state(state, as_json)
        if printed != [line]:
            printed[:] = [line]
            try:
                print(line, flush=True)
            except BrokenPipeError:          # the reader is gone
                sys.stdout = None            # nothing left to flush at exit
                loop.quit()

    def on_properties(_bus, _sender, _path, _interface, _signal, parameters) -> None:
        interface, changed, _invalidated = parameters.unpack()
        if interface == INTERFACE and state:        # before the first GetAll: it has it all
            state.update(changed)
            show()

    def on_state(source, result) -> None:
        try:
            (values,) = source.call_finish(result).unpack()
        except GLib.Error as exc:
            _fail(exc.message)
            return
        state.update(values)
        show()

    def on_appeared(connection, _name, _owner) -> None:
        connection.call(name, path, PROPERTIES_INTERFACE, "GetAll",
                        GLib.Variant("(s)", (INTERFACE,)), None,
                        Gio.DBusCallFlags.NO_AUTO_START, TIMEOUT_MS, None, on_state)

    def on_vanished(_connection, _name) -> None:
        state.clear()
        show()

    subscription = bus.signal_subscribe(name, PROPERTIES_INTERFACE, "PropertiesChanged", path,
                                        None, Gio.DBusSignalFlags.NONE, on_properties)
    watch = Gio.bus_watch_name_on_connection(bus, name, Gio.BusNameWatcherFlags.NONE,
                                             on_appeared, on_vanished)
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    finally:
        Gio.bus_unwatch_name(watch)
        bus.signal_unsubscribe(subscription)
    return 0


__all__ = ["OPTIONS", "format_state", "run", "wants"]
