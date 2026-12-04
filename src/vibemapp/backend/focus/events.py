"""Focus sources that receive JSON events from code inside the compositor
(the KWin script, the GNOME Shell extension). The transport differs; the
events and the state they build are shared here.

Events (one JSON object each):

* ``{"type": "focus", "class", "title", "pid", "output"}``: the focused window
  changed (``class`` ``""`` = nothing focused; ``output`` ``""`` = unknown).
* ``{"type": "title", "title"}``: the focused window's title changed.
* ``{"type": "output", "output"}``: the focused window moved to another monitor.
* ``{"type": "windows", "windows": [{"class", "title"}]}``: open windows,
  most recent or topmost first.
* ``{"type": "bye"}``: the source is going away (GNOME extension disabled).
"""

from __future__ import annotations

import json
import logging

from ...models import RunningApp
from .base import FocusWatcher

log = logging.getLogger(__name__)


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
    if kind == "bye":
        return {"type": kind}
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


class EventFocusWatcher(FocusWatcher):
    """State built from ``parse_event`` events. Subclasses deliver them to
    ``handle_event`` and call ``_set_available(False)`` when the source goes."""

    __gtype_name__ = "KmlEventFocusWatcher"

    SOURCE = "compositor"      # for log messages

    def __init__(self) -> None:
        super().__init__()
        self._available = False
        self._current: tuple[str, str] | None = None
        self._pid: int | None = None
        self._monitor: str | None = None
        self._windows: list[RunningApp] = []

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

    def handle_event(self, text: str) -> None:
        event = parse_event(text)
        if event is None:
            log.debug("Ignoring %s event %r", self.SOURCE, text[:200])
            return
        kind = event["type"]
        if kind == "bye":
            self._set_available(False)
            return
        self._set_available(True)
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
