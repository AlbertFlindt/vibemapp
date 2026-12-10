"""niri focus source (IPC socket).

* The socket is ``$NIRI_SOCKET``. Shells not started by niri may lack it, so we
  also glob ``$XDG_RUNTIME_DIR/niri.*.sock`` and take the newest live one.
* We send the one request ``"EventStream"`` (JSON, newline-terminated). niri
  replies ``{"Ok":"Handled"}`` and then streams one JSON event per line. It
  starts with the full state (``WorkspacesChanged``, ``WindowsChanged``), so
  there's nothing to query. Vibemapp never sends actions.
* Events used: ``WindowsChanged`` (all windows), ``WindowOpenedOrChanged`` (one
  window; if it's focused, no other is), ``WindowClosed``, ``WindowFocusChanged``
  (``id`` or null), ``WindowFocusTimestampChanged`` (most recent first for the
  window list), ``WorkspacesChanged`` and ``WorkspaceActivated`` (the focused
  monitor). Others are ignored.
* The class is the window's ``app_id`` (Wayland app ID; X11 apps through
  xwayland-satellite report their class). The monitor is the output of the
  focused window's workspace, else of the focused workspace.
* If the socket closes (niri restarted) we reconnect with exponential backoff.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import socket

from gi.repository import GLib

from ...models import RunningApp
from .events import EventFocusWatcher
from .hyprland import _fd_add_full, _socket_alive

log = logging.getLogger(__name__)

REQUEST = b'"EventStream"\n'


def find_niri_socket(runtime_dir: str, env_socket: str | None = None) -> str | None:
    """``$NIRI_SOCKET`` if it exists, else the newest live ``niri.*.sock``."""
    if env_socket and os.path.exists(env_socket):
        return env_socket
    candidates: list[tuple[float, str]] = []
    for path in glob.glob(os.path.join(glob.escape(runtime_dir), "niri.*.sock")):
        try:
            candidates.append((os.stat(path).st_mtime, path))
        except OSError:
            continue
    for _mtime, path in sorted(candidates, reverse=True):
        if _socket_alive(path):
            return path
    return None


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _timestamp(value: object) -> float:
    if isinstance(value, dict):
        secs, nanos = _int(value.get("secs")), _int(value.get("nanos"))
        if secs is not None:
            return secs + (nanos or 0) / 1e9
    return 0.0


class NiriState:
    """Windows and workspaces from niri's event stream (no GObject, unit tested)."""

    def __init__(self) -> None:
        self.windows: dict[int, dict] = {}
        self.workspaces: dict[int, dict] = {}
        self.focused: int | None = None
        self.ready = False      # the first WindowsChanged arrived
        self._seq = 0           # our own focus order: niri delays focus_timestamp
        self._order: dict[int, int] = {}

    def _window(self, obj: object) -> int | None:
        if not isinstance(obj, dict) or (wid := _int(obj.get("id"))) is None:
            return None
        pid = _int(obj.get("pid"))
        self.windows[wid] = {
            "app_id": _str(obj.get("app_id")), "title": _str(obj.get("title")),
            "pid": pid if pid and pid > 0 else None,
            "workspace": _int(obj.get("workspace_id")),
            "time": _timestamp(obj.get("focus_timestamp")),
        }
        if obj.get("is_focused") is True:
            self._focus(wid)
        elif self.focused == wid:
            self.focused = None
        return wid

    def _workspaces(self, items: object) -> None:
        if not isinstance(items, list):
            return
        self.workspaces = {}
        for ws in items:
            if isinstance(ws, dict) and (wsid := _int(ws.get("id"))) is not None:
                self.workspaces[wsid] = {"output": _str(ws.get("output")),
                                         "focused": ws.get("is_focused") is True}

    def handle(self, event: dict) -> bool:
        """Apply one event; True if it was one we use."""
        if len(event) != 1:
            return False
        (kind, body), = event.items()
        if not isinstance(body, dict):
            return False
        if kind == "WindowsChanged":
            items = body.get("windows")
            if not isinstance(items, list):
                return False
            self.windows, self.focused, self.ready = {}, None, True
            for w in items:
                self._window(w)
        elif kind == "WindowOpenedOrChanged":
            return self._window(body.get("window")) is not None
        elif kind == "WindowClosed":
            wid = _int(body.get("id"))
            self.windows.pop(wid, None)
            self._order.pop(wid, None)
            if wid == self.focused:
                self.focused = None
        elif kind == "WindowFocusChanged":
            wid = _int(body.get("id"))
            self._focus(wid if wid in self.windows else None)
        elif kind == "WindowFocusTimestampChanged":
            wid = _int(body.get("id"))
            if wid in self.windows:
                self.windows[wid]["time"] = _timestamp(body.get("focus_timestamp"))
        elif kind == "WorkspacesChanged":
            self._workspaces(body.get("workspaces"))
        elif kind == "WorkspaceActivated":
            wsid = _int(body.get("id"))
            if body.get("focused") is True and wsid in self.workspaces:
                for key, ws in self.workspaces.items():
                    ws["focused"] = key == wsid
        else:
            return False
        return True

    def _focus(self, wid: int | None) -> None:
        if wid is not None and wid != self.focused:
            self._seq += 1
            self._order[wid] = self._seq
        self.focused = wid

    def focus(self) -> tuple[str, str, int | None]:
        """(app_class, title, pid); class ``""`` when nothing is focused."""
        w = self.windows.get(self.focused) if self.focused is not None else None
        return (w["app_id"], w["title"], w["pid"]) if w else ("", "", None)

    def monitor(self) -> str | None:
        w = self.windows.get(self.focused) if self.focused is not None else None
        ws = self.workspaces.get(w["workspace"]) if w and w["workspace"] is not None else None
        if ws and ws["output"]:
            return ws["output"]
        for ws in self.workspaces.values():
            if ws["focused"] and ws["output"]:
                return ws["output"]
        return None

    def running_apps(self) -> list[RunningApp]:
        """Most recently focused first (focus seen here, then niri's timestamps),
        one entry per app."""
        seen: dict[str, RunningApp] = {}
        for _wid, w in sorted(self.windows.items(),
                              key=lambda kv: (-self._order.get(kv[0], 0), -kv[1]["time"], -kv[0])):
            if w["app_id"] and w["app_id"] not in seen:
                seen[w["app_id"]] = RunningApp(app_class=w["app_id"], title=w["title"])
        return list(seen.values())


class NiriFocusWatcher(EventFocusWatcher):
    __gtype_name__ = "KmlNiriFocusWatcher"
    SOURCE = "niri"

    MIN_BACKOFF_MS = 250
    MAX_BACKOFF_MS = 10_000

    def __init__(self, runtime_dir: str | None = None, socket_path: str | None = None) -> None:
        super().__init__()
        self._runtime_dir = (runtime_dir or os.environ.get("XDG_RUNTIME_DIR")
                             or f"/run/user/{os.getuid()}")
        self._env_socket = socket_path if socket_path is not None else \
            os.environ.get("NIRI_SOCKET")
        self._state = NiriState()
        self._sock: socket.socket | None = None
        self._watch_id = 0
        self._retry_id = 0
        self._backoff_ms = self.MIN_BACKOFF_MS
        self._buffer = b""
        self._replied = False
        self._refused_logged = False
        self._started = False

    def list_running_apps(self) -> list[RunningApp]:
        return self._state.running_apps()

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._connect()

    def stop(self) -> None:
        self._started = False
        if self._retry_id:
            GLib.source_remove(self._retry_id)
            self._retry_id = 0
        self._drop_socket()
        self._set_available(False)

    # -- connection --

    def _connect(self) -> None:
        self._retry_id = 0
        if not self._started:
            return
        path = find_niri_socket(self._runtime_dir, self._env_socket)
        if path is None:
            self._schedule_retry()
            return
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(0.5)
            s.connect(path)
            s.sendall(REQUEST)
            s.setblocking(False)
        except OSError as exc:
            s.close()
            log.debug("niri connect failed: %s", exc)
            self._env_socket = None      # a stale $NIRI_SOCKET shouldn't block discovery
            self._schedule_retry()
            return
        self._sock = s
        self._buffer = b""
        self._replied = False
        self._state = NiriState()
        self._watch_id = _fd_add_full(
            GLib.PRIORITY_DEFAULT, s.fileno(),
            GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, self._on_io)

    def _schedule_retry(self) -> None:
        if not self._started or self._retry_id:
            return
        delay = self._backoff_ms
        self._backoff_ms = min(self._backoff_ms * 2, self.MAX_BACKOFF_MS)
        self._retry_id = GLib.timeout_add(delay, self._on_retry)

    def _on_retry(self) -> bool:
        self._retry_id = 0
        self._connect()
        return GLib.SOURCE_REMOVE

    def _drop_socket(self) -> None:
        if self._watch_id:
            GLib.source_remove(self._watch_id)
            self._watch_id = 0
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def _lost(self) -> None:
        log.info("niri event stream closed; reconnecting")
        self._watch_id = 0      # the source is removed by returning SOURCE_REMOVE
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        self._set_available(False)
        self._schedule_retry()

    def _on_io(self, _fd: int, condition: GLib.IOCondition) -> bool:
        if self._sock is None:
            return GLib.SOURCE_REMOVE
        if condition & GLib.IOCondition.IN:
            try:
                data = self._sock.recv(65536)
            except BlockingIOError:
                return GLib.SOURCE_CONTINUE
            except OSError:
                data = b""
            if data:
                self._buffer += data
                *lines, self._buffer = self._buffer.split(b"\n")
                for raw in lines:
                    if not self.handle_line(raw.decode("utf-8", errors="replace")):
                        self._watch_id = 0      # removed by returning SOURCE_REMOVE
                        self._drop_socket()
                        self._set_available(False)
                        self._schedule_retry()
                        return GLib.SOURCE_REMOVE
                return GLib.SOURCE_CONTINUE
            self._lost()
            return GLib.SOURCE_REMOVE
        self._lost()
        return GLib.SOURCE_REMOVE

    # -- events --

    def handle_line(self, line: str) -> bool:
        """Handle one line of the stream; False if niri refused the request."""
        if not line.strip():
            return True
        try:
            obj = json.loads(line)
        except ValueError:
            log.debug("Ignoring niri line %r", line[:200])
            return True
        if not isinstance(obj, dict):
            return True
        if not self._replied:
            self._replied = True
            if "Ok" not in obj:
                (log.debug if self._refused_logged else log.warning)(
                    "niri refused the event stream: %s", line[:200])
                self._refused_logged = True
                return False
            self._backoff_ms = self.MIN_BACKOFF_MS
            self._set_available(True)
            return True
        if self._state.handle(obj) and self._state.ready:
            monitor = self._state.monitor()
            if monitor:
                self._set_monitor(monitor)
            self._set_focus(*self._state.focus())
        return True
