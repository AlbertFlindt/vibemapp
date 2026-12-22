"""Hyprland focus source (IPC sockets).

* Event socket ``$XDG_RUNTIME_DIR/hypr/<sig>/.socket2.sock`` streams lines like
  ``activewindow>>kitty,nvim foo.py``. The title can contain commas, so only
  the first comma is split. ``activewindow>>,`` means nothing is focused.
* Command socket ``.socket.sock``: one request per connection. We only send
  read-only ``j/activewindow``, ``j/clients``, ``j/monitors``, ``j/workspaces``
  and ``j/devices``.
* The focused monitor comes from ``focusedmon>>NAME,WORKSPACE`` /
  ``focusedmonv2>>NAME,WORKSPACEID`` (initially from ``j/monitors``).
* The active workspace is the focused monitor's in ``j/monitors``, asked again on
  every workspace event: what the events carry differs between Hyprland versions
  (name or address), the JSON ``name`` doesn't. An open special workspace counts.
* The keyboard layout is the ZSA keyboard's (Hyprland keeps one per keyboard),
  from ``activelayout>>KEYBOARD,LAYOUT``, initially from ``j/devices``.
* Instance discovery: ``$HYPRLAND_INSTANCE_SIGNATURE`` first, then the newest
  live ``hypr/*/.socket2.sock`` (the env var is often missing in shells that
  weren't started by Hyprland).
* If the event socket closes (Hyprland restarted) we reconnect with
  exponential backoff and re-discover the instance.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import socket

from gi.repository import GLib

try:   # GLib >= 2.80 moved the Unix helpers; the GLib.unix_* aliases warn.
    import gi
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix
    _fd_add_full = GLibUnix.fd_add_full
except (ImportError, ValueError, AttributeError):   # pragma: no cover - older GLib
    _fd_add_full = GLib.unix_fd_add_full

from ...models import RunningApp
from . import xkb
from .base import FocusWatcher

log = logging.getLogger(__name__)

EVENT_SOCKET = ".socket2.sock"
COMMAND_SOCKET = ".socket.sock"


def _socket_alive(path: str, timeout: float = 0.2) -> bool:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        return True
    except OSError:
        return False
    finally:
        s.close()


def find_hyprland_instance(runtime_dir: str, signature: str | None = None) -> str | None:
    """Return the instance directory containing the IPC sockets, or None."""
    roots = [os.path.join(runtime_dir, "hypr")]
    if signature:
        for root in roots:
            d = os.path.join(root, signature)
            if os.path.exists(os.path.join(d, EVENT_SOCKET)):
                return d
    candidates: list[tuple[float, str]] = []
    for root in roots:
        for sock in glob.glob(os.path.join(glob.escape(root), "*", EVENT_SOCKET)):
            d = os.path.dirname(sock)
            try:
                mtime = os.stat(d).st_mtime
            except OSError:
                continue
            candidates.append((mtime, d))
    for _mtime, d in sorted(candidates, reverse=True):
        # Probe the command socket: a probe on the event socket would show up
        # as a (short-lived) event subscriber.
        if _socket_alive(os.path.join(d, COMMAND_SOCKET)):
            return d
    return None


def parse_event_line(line: str) -> tuple[str, str] | None:
    """``"name>>data"`` -> (name, data)."""
    name, sep, data = line.partition(">>")
    if not sep:
        return None
    return name, data


def parse_activewindow(data: str) -> tuple[str, str]:
    """``activewindow`` payload ``class,title``. Split on the first comma only."""
    app_class, _sep, title = data.partition(",")
    return app_class, title


def parse_activewindow_json(text: str) -> tuple[str, str]:
    try:
        obj = json.loads(text)
    except ValueError:
        return "", ""
    if not isinstance(obj, dict):
        return "", ""
    return str(obj.get("class") or ""), str(obj.get("title") or "")


def normalize_address(addr: str) -> str | None:
    """Event payloads use bare hex (``55791bcb6d20``); JSON uses ``0x55791bcb6d20``."""
    addr = addr.strip().lower()
    if addr.startswith("0x"):
        addr = addr[2:]
    return addr or None


def _valid_pid(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def parse_clients_json(text: str) -> list[RunningApp]:
    try:
        clients = json.loads(text)
    except ValueError:
        return []
    if not isinstance(clients, list):
        return []
    clients = [c for c in clients if isinstance(c, dict) and c.get("class")]
    clients.sort(key=lambda c: c.get("focusHistoryID", 1 << 30)
                 if isinstance(c.get("focusHistoryID"), int) and c.get("focusHistoryID", -1) >= 0
                 else 1 << 30)
    seen: dict[str, RunningApp] = {}
    for c in clients:
        cls = str(c["class"])
        if cls not in seen:
            seen[cls] = RunningApp(app_class=cls, title=str(c.get("title") or ""))
    return list(seen.values())


def parse_focusedmon(data: str) -> str | None:
    """``focusedmon``/``focusedmonv2`` payload ``MONNAME,WORKSPACE`` -> name.
    Connector names never contain commas; workspace names may."""
    name = data.partition(",")[0].strip()
    return name or None


def parse_monitors_json(text: str) -> str | None:
    """Name of the focused monitor in ``j/monitors`` output, or None."""
    try:
        monitors = json.loads(text)
    except ValueError:
        return None
    if not isinstance(monitors, list):
        return None
    for mon in monitors:
        if isinstance(mon, dict) and mon.get("focused") is True and mon.get("name"):
            return str(mon["name"])
    return None


def parse_active_workspace_json(text: str) -> str | None:
    """Name of the focused monitor's workspace in ``j/monitors`` output; the
    special workspace (``special:magic``) while one is open on it."""
    try:
        monitors = json.loads(text)
    except ValueError:
        return None
    for mon in monitors if isinstance(monitors, list) else []:
        if not isinstance(mon, dict) or mon.get("focused") is not True:
            continue
        for key in ("specialWorkspace", "activeWorkspace"):
            workspace = mon.get(key)
            if isinstance(workspace, dict) and workspace.get("name"):
                return str(workspace["name"])
    return None


def parse_workspaces_json(text: str) -> list[str]:
    """Workspace names in ``j/workspaces`` output: numbers first, in order."""
    try:
        items = json.loads(text)
    except ValueError:
        return []
    names = {str(w["name"]) for w in (items if isinstance(items, list) else [])
             if isinstance(w, dict) and w.get("name")}
    return sorted(names, key=lambda n: (not n.isdecimal(), int(n) if n.isdecimal() else 0, n))


# Parts of the names Hyprland gives ZSA keyboards ("zsa-technology-labs-voyager").
_ZSA_KEYBOARDS = ("zsa", "voyager", "moonlander", "ergodox", "planck")


def is_zsa_keyboard(name: str) -> bool:
    return any(part in name.lower() for part in _ZSA_KEYBOARDS)


def parse_activelayout(data: str) -> tuple[str, str]:
    """``KEYBOARD,LAYOUT``. Layout names can contain commas ("English (US, intl.)")."""
    keyboard, _sep, layout = data.partition(",")
    return keyboard, layout.strip()


def _keyboards(text: str) -> list[dict]:
    try:
        devices = json.loads(text)
    except ValueError:
        return []
    items = devices.get("keyboards") if isinstance(devices, dict) else None
    return [k for k in items if isinstance(k, dict)] if isinstance(items, list) else []


def pick_keyboard(keyboards: list[dict]) -> dict | None:
    """The keyboard whose layout counts: the ZSA one (its main interface if
    Hyprland says so), else Hyprland's main keyboard, e.g. behind a key remapper."""
    ranked = sorted(keyboards, key=lambda k: (not is_zsa_keyboard(str(k.get("name") or "")),
                                              k.get("main") is not True))
    return ranked[0] if ranked else None


def _valid_layout(name: object) -> str | None:
    """Hyprland says "none" or "error" for a keyboard without a keymap."""
    return name if isinstance(name, str) and name not in ("", "none", "error") else None


class HyprlandFocusWatcher(FocusWatcher):
    __gtype_name__ = "KmlHyprlandFocusWatcher"
    REPORTS_DESKTOP_STATE = True

    MIN_BACKOFF_MS = 250
    MAX_BACKOFF_MS = 10_000

    def __init__(self, runtime_dir: str | None = None, signature: str | None = None) -> None:
        super().__init__()
        self._runtime_dir = (runtime_dir or os.environ.get("XDG_RUNTIME_DIR")
                             or f"/run/user/{os.getuid()}")
        self._signature = signature if signature is not None else \
            os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        self._instance_dir: str | None = None
        self._sock: socket.socket | None = None
        self._watch_id = 0
        self._retry_id = 0
        self._requery_id = 0
        self._backoff_ms = self.MIN_BACKOFF_MS
        self._buffer = b""
        self._current: tuple[str, str] | None = None
        self._pid: int | None = None
        self._active_address: str | None = None
        self._monitor: str | None = None
        self._workspace: str | None = None
        self._keyboard_layout: str | None = None
        self._available = False
        self._started = False

    # -- public --

    def available(self) -> bool:
        return self._available

    def current(self) -> tuple[str, str] | None:
        return self._current

    def current_monitor(self) -> str | None:
        return self._monitor

    def current_workspace(self) -> str | None:
        return self._workspace

    def current_keyboard_layout(self) -> str | None:
        return self._keyboard_layout

    def list_workspaces(self) -> list[str]:
        text = self.query("j/workspaces")
        return parse_workspaces_json(text) if text else []

    def list_keyboard_layouts(self) -> list[str]:
        """The configured layouts by name, the selected one included."""
        text = self.query("j/devices")
        keyboard = pick_keyboard(_keyboards(text)) if text else None
        names = xkb.layout_names(str(keyboard.get("layout") or ""),
                                 str(keyboard.get("variant") or "")) if keyboard else []
        if self._keyboard_layout and self._keyboard_layout not in names:
            names.append(self._keyboard_layout)
        return names

    @property
    def instance_dir(self) -> str | None:
        return self._instance_dir

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._connect()

    def stop(self) -> None:
        self._started = False
        for attr in ("_retry_id", "_requery_id"):
            sid = getattr(self, attr)
            if sid:
                GLib.source_remove(sid)
                setattr(self, attr, 0)
        self._drop_socket()
        self._set_available(False)

    def query(self, command: str, timeout: float = 0.5) -> str | None:
        """Send a read-only command (``j/...``) to the command socket."""
        if not command.startswith("j/"):
            raise ValueError("only read-only j/ queries are allowed")
        d = self._instance_dir or find_hyprland_instance(self._runtime_dir, self._signature)
        if d is None:
            return None
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(os.path.join(d, COMMAND_SOCKET))
            s.sendall(command.encode())
            chunks = []
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks).decode("utf-8", errors="replace")
        except OSError as exc:
            log.debug("hyprland query %s failed: %s", command, exc)
            return None
        finally:
            s.close()

    def list_running_apps(self) -> list[RunningApp]:
        text = self.query("j/clients")
        return parse_clients_json(text) if text else []

    # -- connection --

    def _connect(self) -> None:
        self._retry_id = 0
        if not self._started:
            return
        d = find_hyprland_instance(self._runtime_dir, self._signature)
        if d is None:
            self._schedule_retry()
            return
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(0.5)
            s.connect(os.path.join(d, EVENT_SOCKET))
            s.setblocking(False)
        except OSError as exc:
            s.close()
            log.debug("hyprland connect failed: %s", exc)
            # A stale env signature shouldn't block discovery forever.
            self._signature = None
            self._schedule_retry()
            return
        self._instance_dir = d
        self._sock = s
        self._buffer = b""
        self._backoff_ms = self.MIN_BACKOFF_MS
        self._watch_id = _fd_add_full(
            GLib.PRIORITY_DEFAULT, s.fileno(),
            GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
            self._on_io)
        self._set_available(True)
        self._refresh_active()
        self._refresh_monitor()
        self._refresh_workspace()
        self._refresh_keyboard_layout()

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
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _lost(self) -> None:
        log.info("Hyprland event socket closed; reconnecting")
        self._watch_id = 0      # the source is being removed by returning False
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        self._instance_dir = None
        self._set_available(False)
        self._schedule_retry()

    def _set_available(self, value: bool) -> None:
        if value != self._available:
            self._available = value
            self.emit("availability-changed", value)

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
                self._feed(data)
                return GLib.SOURCE_CONTINUE
            self._lost()
            return GLib.SOURCE_REMOVE
        if condition & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            self._lost()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    # -- events --

    def _feed(self, data: bytes) -> None:
        self._buffer += data
        *lines, self._buffer = self._buffer.split(b"\n")
        for raw in lines:
            self.handle_line(raw.decode("utf-8", errors="replace"))

    def handle_line(self, line: str) -> None:
        parsed = parse_event_line(line)
        if parsed is None:
            return
        name, data = parsed
        if name == "activewindow":
            app_class, title = parse_activewindow(data)
            # activewindow>> has no pid; one j/activewindow round trip (~0.1 ms)
            # gives it, accepted only if the class still matches.
            pid = self._lookup_active_pid(app_class) if app_class else None
            self._set_focus(app_class, title, pid)
        elif name == "activewindowv2":
            self._active_address = normalize_address(data.strip().strip(","))
        elif name == "windowtitlev2":
            addr, _sep, title = data.partition(",")
            if self._current and self._active_address and \
                    normalize_address(addr) == self._active_address:
                self._set_focus(self._current[0], title, self._pid)
        elif name in ("focusedmon", "focusedmonv2"):
            monitor = parse_focusedmon(data)
            if monitor:
                self._set_monitor(monitor)
            if name == "focusedmon":       # always sent along with the v2 event
                self._refresh_workspace()
        elif name in ("workspace", "activespecial", "renameworkspace", "moveworkspace"):
            self._refresh_workspace()
        elif name == "activelayout":
            self._on_activelayout(*parse_activelayout(data))
        elif name == "closewindow":
            if self._active_address and normalize_address(data) == self._active_address:
                # Hyprland normally follows up with activewindow; re-query to be safe.
                self._schedule_requery()

    def _schedule_requery(self) -> None:
        if self._requery_id:
            return

        def run() -> bool:
            self._requery_id = 0
            self._refresh_active()
            return GLib.SOURCE_REMOVE
        self._requery_id = GLib.timeout_add(150, run)

    def _refresh_active(self) -> None:
        text = self.query("j/activewindow")
        if text is None:
            return
        pid = None
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                self._active_address = normalize_address(str(obj.get("address") or ""))
                pid = _valid_pid(obj.get("pid"))
        except ValueError:
            pass
        self._set_focus(*parse_activewindow_json(text), pid)

    def _refresh_monitor(self) -> None:
        text = self.query("j/monitors")
        monitor = parse_monitors_json(text) if text else None
        if monitor:
            self._set_monitor(monitor)

    def _refresh_workspace(self) -> None:
        text = self.query("j/monitors")
        workspace = parse_active_workspace_json(text) if text else None
        if workspace and workspace != self._workspace:
            self._workspace = workspace
            self.emit("desktop-state-changed")

    def _refresh_keyboard_layout(self) -> None:
        text = self.query("j/devices")
        keyboard = pick_keyboard(_keyboards(text)) if text else None
        if keyboard is not None:
            self._set_keyboard_layout(_valid_layout(keyboard.get("active_keymap")))

    def _on_activelayout(self, keyboard: str, layout: str) -> None:
        if is_zsa_keyboard(keyboard):
            self._set_keyboard_layout(_valid_layout(layout))
        else:
            # Another keyboard: it only counts if no ZSA keyboard is known by name.
            self._refresh_keyboard_layout()

    def _set_keyboard_layout(self, layout: str | None) -> None:
        if layout and layout != self._keyboard_layout:
            self._keyboard_layout = layout
            self.emit("desktop-state-changed")

    def _set_monitor(self, monitor: str) -> None:
        if monitor != self._monitor:
            self._monitor = monitor
            self.emit("monitor-changed", monitor)

    def current_pid(self) -> int | None:
        return self._pid

    def _lookup_active_pid(self, app_class: str) -> int | None:
        text = self.query("j/activewindow", timeout=0.2)
        if not text:
            return None
        try:
            obj = json.loads(text)
        except ValueError:
            return None
        if not isinstance(obj, dict) or str(obj.get("class") or "") != app_class:
            return None
        self._active_address = normalize_address(str(obj.get("address") or "")) \
            or self._active_address
        return _valid_pid(obj.get("pid"))

    def _set_focus(self, app_class: str, title: str, pid: int | None = None) -> None:
        value = (app_class, title)
        if value == self._current and pid == self._pid:
            return
        self._pid = pid
        self._current = value
        self.emit("focus-changed", app_class, title)
