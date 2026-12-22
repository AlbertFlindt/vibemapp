"""Abstract focus source, subclassed per compositor."""

from __future__ import annotations

from gi.repository import GObject

from ...models import RunningApp


class FocusWatcher(GObject.Object):
    """Reports the focused window as ``focus-changed(app_class, title)``.

    ``app_class`` is ``""`` when no window is focused. Signals are emitted on
    the GLib main loop. ``availability-changed(bool)`` fires when the
    source appears or goes away (for example when the compositor restarts).
    ``monitor-changed(connector)`` fires when the focused monitor changes.
    ``desktop-state-changed`` fires when the active workspace or the keyboard
    layout changes, only from sources with ``REPORTS_DESKTOP_STATE``.
    """

    __gtype_name__ = "KmlFocusWatcher"
    __gsignals__ = {
        "focus-changed": (GObject.SignalFlags.RUN_LAST, None, (str, str)),
        "availability-changed": (GObject.SignalFlags.RUN_LAST, None, (bool,)),
        "monitor-changed": (GObject.SignalFlags.RUN_LAST, None, (str,)),
        "desktop-state-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    # Whether workspaces and keyboard layouts are reported (for rules by them).
    REPORTS_DESKTOP_STATE = False

    def available(self) -> bool:
        """True when the focus source is reachable right now."""
        raise NotImplementedError

    def list_running_apps(self) -> list[RunningApp]:
        raise NotImplementedError

    def current(self) -> tuple[str, str] | None:
        """Last known (app_class, title), or None if unknown."""
        return None

    def current_monitor(self) -> str | None:
        """Connector name of the focused monitor ("DP-1"), if known."""
        return None

    def current_workspace(self) -> str | None:
        """Name of the focused monitor's workspace, if known."""
        return None

    def current_keyboard_layout(self) -> str | None:
        """Name of the selected keyboard layout ("Danish"), if known."""
        return None

    def list_workspaces(self) -> list[str]:
        return []

    def list_keyboard_layouts(self) -> list[str]:
        return []

    def current_pid(self) -> int | None:
        """Process id of the focused window, if known. Up to date whenever
        ``focus-changed`` is emitted."""
        return None

    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError


class NullFocusWatcher(FocusWatcher):
    """Used when no supported compositor is detected."""

    __gtype_name__ = "KmlNullFocusWatcher"

    def available(self) -> bool:
        return False

    def list_running_apps(self) -> list[RunningApp]:
        return []

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass
