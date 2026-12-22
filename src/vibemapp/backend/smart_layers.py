"""Smart Layers: pick a keyboard layer from the focused application.

No GTK dependency. Timers go through an injectable ``Scheduler``. The default
uses GLib, imported lazily, and tests use a manual clock.

Rules file: ``$XDG_CONFIG_HOME/vibemapp/smart-layers.json``::

    {"version": 1,
     "layouts": {"<layout_id>": {"fallback": 0 | null,
                                 "rules": [{AppRule fields}, ...]}}}

It's written atomically (temp file in the same directory, fsync, rename).
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import asdict
from typing import Any, Callable, Protocol

from ..appid import BASE_APP_ID, is_own_app_class
from ..models import AppRule, RuleMatch

log = logging.getLogger(__name__)

APP_ID = BASE_APP_ID
FILE_VERSION = 1
DEFAULT_LAYOUT_KEY = "_default"   # rules for firmware that reports no layout id
DEFAULT_DEBOUNCE_MS = 50
# Treat keys as released after this long without any key event, in case a KEYUP got lost.
HELD_KEYS_TIMEOUT_MS = 10_000


def default_rules_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "vibemapp", "smart-layers.json")


# --- persistence ------------------------------------------------------------------

def rule_to_json(rule: AppRule) -> dict[str, Any]:
    data = asdict(rule)
    data["match"] = RuleMatch(rule.match).value
    return data


def rule_from_json(obj: Any) -> AppRule | None:
    if not isinstance(obj, dict):
        return None
    app_class = obj.get("app_class")
    layer = obj.get("layer_index")
    try:
        match = RuleMatch(obj.get("match") or RuleMatch.APP.value)   # missing -> APP (v0.1/0.2 files)
    except ValueError:
        log.warning("Skipping rule with unknown match kind %r", obj.get("match"))
        return None
    if not isinstance(app_class, str) or isinstance(layer, bool) \
            or not isinstance(layer, int) or layer < 0:
        return None
    if not app_class and match != RuleMatch.STEAM_GAME:   # "" = any Steam game
        return None
    pattern = obj.get("title_pattern")
    icon = obj.get("icon_name")
    name = obj.get("display_name")
    return AppRule(
        app_class=app_class,
        display_name=name if isinstance(name, str) and name else (app_class or "Steam"),
        layer_index=layer,
        title_pattern=pattern if isinstance(pattern, str) and pattern else None,
        enabled=bool(obj.get("enabled", True)),
        icon_name=icon if isinstance(icon, str) and icon else None,
        match=match,
        show_hold_actions=bool(obj.get("show_hold_actions", True)),
        show_held_modifiers=bool(obj.get("show_held_modifiers", True)),
        show_pointer=bool(obj.get("show_pointer", True)),
    )


def _valid_fallback(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


class RulesStore:
    """Rules per Oryx layout id, persisted to a JSON file."""

    def __init__(self, path: str | None = None) -> None:
        self.path = path or default_rules_path()
        self._layouts: dict[str, tuple[list[AppRule], int | None]] = {}
        self._extra: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        self._layouts = {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("Can't read %s: %s", self.path, exc)
            self._backup_corrupt()
            return
        if not isinstance(data, dict):
            return
        layouts = data.get("layouts")
        if not isinstance(layouts, dict):
            return
        for layout_id, entry in layouts.items():
            if not isinstance(entry, dict):
                continue
            rules = [r for r in (rule_from_json(o) for o in entry.get("rules") or [])
                     if r is not None]
            self._layouts[str(layout_id)] = (rules, _valid_fallback(entry.get("fallback")))

    def _backup_corrupt(self) -> None:
        try:
            os.replace(self.path, self.path + ".corrupt")
        except OSError:
            pass

    def layout_ids(self) -> list[str]:
        return list(self._layouts)

    def get(self, layout_id: str) -> tuple[list[AppRule], int | None]:
        rules, fallback = self._layouts.get(layout_id, ([], None))
        return list(rules), fallback

    def set(self, layout_id: str, rules: list[AppRule], fallback: int | None) -> None:
        self._layouts[layout_id] = (list(rules), fallback)
        self.save()

    def to_json(self) -> dict[str, Any]:
        return {
            "version": FILE_VERSION,
            "layouts": {
                lid: {"fallback": fb, "rules": [rule_to_json(r) for r in rules]}
                for lid, (rules, fb) in self._layouts.items()
            },
        }

    def save(self) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".smart-layers.", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.to_json(), f, indent=2, ensure_ascii=False)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# --- rule files (import/export) ---------------------------------------------------

RULE_FILE_FORMAT = "vibemapp-smart-layers-rules"
RULE_FILE_VERSION = 1


class RuleFileError(ValueError):
    """The file isn't a Smart Layers rule set."""


def rules_to_file(rules: list[AppRule], fallback: int | None,
                  layout_title: str | None = None) -> dict[str, Any]:
    """A shareable rule set: one layout's rules and fallback layer. The layout's
    title is only a hint for people; layers are by index."""
    return {
        "format": RULE_FILE_FORMAT,
        "version": RULE_FILE_VERSION,
        "layout": layout_title or "",
        "fallback": fallback,
        "rules": [rule_to_json(r) for r in rules],
    }


def rules_from_file(data: Any) -> tuple[list[AppRule], int | None, int]:
    """Rules, fallback and the number of entries that weren't valid rules.

    Reads a file from ``rules_to_file``, a bare list of rules, or the whole
    ``smart-layers.json`` when it holds a single layout. Newer versions of the
    file are read as far as they're understood (fields are additive)."""
    entries: Any
    fallback: Any = None
    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict) and isinstance(data.get("rules"), list):
        entries, fallback = data["rules"], data.get("fallback")
    elif isinstance(data, dict) and isinstance(data.get("layouts"), dict):
        layouts = [e for e in data["layouts"].values() if isinstance(e, dict)]
        if len(layouts) != 1:
            raise RuleFileError("several layouts" if layouts else "no rules")
        entries = layouts[0].get("rules") or []
        fallback = layouts[0].get("fallback")
        if not isinstance(entries, list):
            raise RuleFileError("no rules")
    else:
        raise RuleFileError("no rules")
    rules = [r for r in (rule_from_json(o) for o in entries) if r is not None]
    return rules, _valid_fallback(fallback), len(entries) - len(rules)


def read_rule_file(path: str) -> tuple[list[AppRule], int | None, int]:
    """``rules_from_file`` for a path. Raises ``OSError`` or ``RuleFileError``."""
    with open(path, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except ValueError as exc:
            raise RuleFileError(str(exc)) from exc
    return rules_from_file(data)


def write_rule_file(path: str, rules: list[AppRule], fallback: int | None,
                    layout_title: str | None = None) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rules_to_file(rules, fallback, layout_title), f, indent=2, ensure_ascii=False)
        f.write("\n")


# --- matching ------------------------------------------------------------------------

_regex_cache: dict[str, re.Pattern[str] | None] = {}


def _compile(pattern: str) -> re.Pattern[str] | None:
    """Compiled + cached; invalid patterns are logged once and never match."""
    if pattern not in _regex_cache:
        try:
            _regex_cache[pattern] = re.compile(pattern)
        except re.error as exc:
            log.warning("Invalid regex %r: %s", pattern, exc)
            _regex_cache[pattern] = None
    return _regex_cache[pattern]


def valid_pattern(pattern: str) -> bool:
    return _compile(pattern) is not None


def _target_matches(rule: AppRule, app_class: str, steam_app_id: str | None,
                    workspace: str | None, keyboard_layout: str | None) -> bool:
    kind = RuleMatch(rule.match)
    if kind == RuleMatch.WORKSPACE:
        return rule.app_class == workspace
    if kind == RuleMatch.KEYBOARD_LAYOUT:
        return rule.app_class == keyboard_layout
    if kind == RuleMatch.APP:
        return rule.app_class == app_class
    if kind == RuleMatch.CLASS_PATTERN:
        rx = _compile(rule.app_class)
        return rx is not None and rx.fullmatch(app_class) is not None
    if kind == RuleMatch.STEAM_GAME:
        if steam_app_id is None:
            return False
        return rule.app_class == "" or rule.app_class == steam_app_id
    return False


def rule_matches(rule: AppRule, app_class: str, title: str,
                 steam_app_id: str | None = None, workspace: str | None = None,
                 keyboard_layout: str | None = None) -> bool:
    if not rule.enabled or not _target_matches(rule, app_class, steam_app_id,
                                               workspace, keyboard_layout):
        return False
    if rule.title_pattern:
        rx = _compile(rule.title_pattern)
        if rx is None or rx.search(title) is None:
            return False
    return True


def match_rule(rules: list[AppRule], app_class: str, title: str,
               steam_app_id: str | None = None, workspace: str | None = None,
               keyboard_layout: str | None = None) -> AppRule | None:
    """First enabled matching rule (see ``RuleMatch``) whose title regex also matches.
    With no focused window ``app_class`` is ""; desktop rules match all the same."""
    for rule in rules:
        if rule_matches(rule, app_class, title, steam_app_id, workspace, keyboard_layout):
            return rule
    return None


# --- scheduling ---------------------------------------------------------------------

class Scheduler(Protocol):
    def schedule(self, delay_ms: int, fn: Callable[[], None]) -> object: ...
    def cancel(self, handle: object) -> None: ...


class GLibScheduler:
    def schedule(self, delay_ms: int, fn: Callable[[], None]) -> object:
        from gi.repository import GLib

        def run() -> bool:
            fn()
            return GLib.SOURCE_REMOVE
        return GLib.timeout_add(max(0, delay_ms), run)

    def cancel(self, handle: object) -> None:
        from gi.repository import GLib
        GLib.source_remove(handle)  # type: ignore[arg-type]


# --- engine ---------------------------------------------------------------------------

class SmartLayersEngine:
    """Turns focus changes into set-layer requests.

    * ``send_layer(n)`` is called to switch the keyboard (``layer_move``).
    * ``on_applied(app_class, n)`` is called after a switch (``""`` for fallback).
    * ``on_rules_changed()`` is called when the active rule set changes.

    The engine is paused unless both ``enabled`` and ``connected`` are true.
    Enabling or connecting re-evaluates the current focus immediately.

    While any key is held, switching is deferred until the last key is released.
    ``send_layer`` is ``layer_move``, which turns off every other layer, so
    switching mid-hold would drop a momentary layer (MO/LT) the user is holding,
    e.g. when Super+arrow on a held layer moves focus to another window.

    A focus change to another app (and enable, connect, rule edits) re-asserts
    the target layer even if it's unchanged. A title-only change (same class)
    sends a layer only when the matched target changes, so a shell that sets
    the title on every command doesn't undo a layer the user toggled by hand. The
    same goes for a new workspace or keyboard layout (``set_desktop_state``).

    A held layer (``hold``) is left alone whatever happens until it's released or the
    keyboard disconnects. Releasing evaluates again; when that picks no layer
    and the keyboard is still on the held one, it goes back to layer 0.
    """

    def __init__(self, store: RulesStore,
                 send_layer: Callable[[int], None],
                 on_applied: Callable[[str, int], None] | None = None,
                 on_rules_changed: Callable[[], None] | None = None,
                 on_hold_changed: Callable[[], None] | None = None,
                 *, scheduler: Scheduler | None = None,
                 debounce_ms: int = DEFAULT_DEBOUNCE_MS,
                 held_timeout_ms: int = HELD_KEYS_TIMEOUT_MS,
                 own_app_class: str = APP_ID) -> None:
        self._store = store
        self._send_layer = send_layer
        self._on_applied = on_applied
        self._on_rules_changed = on_rules_changed
        self._on_hold_changed = on_hold_changed
        self._scheduler: Scheduler = scheduler or GLibScheduler()
        self._debounce_ms = debounce_ms
        self._held_timeout_ms = held_timeout_ms
        self._own_app_class = own_app_class

        self._layout_id: str | None = None
        self._rules: list[AppRule] = []
        self._fallback: int | None = None
        self._enabled = False
        self._connected = False
        self.layer_count: int | None = None   # known number of layers, for validation

        self._focus: tuple[str, str] | None = None
        self._focus_steam_app_id: str | None = None
        self._workspace: str | None = None
        self._keyboard_layout: str | None = None
        self._held: int | None = None
        self._released: int | None = None      # just released, not evaluated yet
        self._last_sent: int | None = None
        self._reported: int | None = None
        self._pending: object | None = None
        self._keys_held = False
        self._deferred = False           # an evaluation is waiting for the keys to be released
        self._held_timer: object | None = None
        self._last_target: int | None = None   # target of the last evaluation
        self._reassert = True            # send even if the target didn't change

    # -- state --

    @property
    def layout_id(self) -> str | None:
        return self._layout_id

    @property
    def rules(self) -> list[AppRule]:
        return list(self._rules)

    @property
    def fallback(self) -> int | None:
        return self._fallback

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def focus(self) -> tuple[str, str] | None:
        return self._focus

    @property
    def last_sent(self) -> int | None:
        return self._last_sent

    @property
    def held(self) -> int | None:
        return self._held

    def hold(self, layer: int) -> None:
        """Switch to ``layer`` and keep it until ``release`` (also with Smart Layers off)."""
        if not self._connected:
            return
        changed, self._held = self._held != layer, layer
        self._released = None
        self._cancel_pending()
        # Taken as confirmed, so a release right after knows which layer to leave.
        self._last_sent = self._reported = layer
        self._send_layer(layer)
        if changed:
            self._notify_hold()

    def release(self) -> None:
        if self._held is None:
            return
        self._released, self._held = self._held, None
        if self._active:
            self.reevaluate()
        else:
            self._leave_released()
        self._notify_hold()

    def set_layout(self, layout_id: str | None) -> None:
        """Load the rule set for ``layout_id`` (None means no layout, so no rules)."""
        self._layout_id = layout_id
        if layout_id is None:
            self._rules, self._fallback = [], None
        else:
            self._rules, self._fallback = self._store.get(layout_id)
        self._last_sent = None
        self._notify_rules()
        self.reevaluate()

    def set_rules(self, rules: list[AppRule]) -> None:
        if self._layout_id is None:
            raise RuntimeError("no layout loaded")
        self._rules = list(rules)
        self._store.set(self._layout_id, self._rules, self._fallback)
        self._notify_rules()
        self.reevaluate()

    def set_fallback(self, index: int | None) -> None:
        if self._layout_id is None:
            raise RuntimeError("no layout loaded")
        self._fallback = index
        self._store.set(self._layout_id, self._rules, self._fallback)
        self._notify_rules()
        self.reevaluate()

    def set_enabled(self, enabled: bool) -> None:
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            self.reevaluate()
        else:
            self._cancel_pending()
            self._leave_released()

    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        self._last_sent = None
        self._reported = None
        if not connected:
            self._release_keys()
            self._released = None
            if self._held is not None:
                self._held = None
                self._notify_hold()
        if connected:
            self.reevaluate()
        else:
            self._cancel_pending()

    def keyboard_layer_changed(self, layer: int) -> None:
        self._reported = layer

    def key_activity(self, keys_held: bool) -> None:
        """Call on every key event with whether any key is still held down."""
        self._cancel_held_timer()
        if keys_held:
            self._keys_held = True
            self._held_timer = self._scheduler.schedule(self._held_timeout_ms,
                                                        self._on_held_timeout)
        elif self._keys_held:
            self._keys_held = False
            if self._deferred:
                self._deferred = False
                if self._active:
                    self._schedule(self._debounce_ms)

    def focus_changed(self, app_class: str, title: str,
                      steam_app_id: str | None = None) -> None:
        if app_class == self._own_app_class or is_own_app_class(app_class):
            return     # don't reset the layer when our own window takes focus
        if self._focus is None or self._focus[0] != app_class \
                or self._focus_steam_app_id != steam_app_id:
            self._reassert = True
        self._focus = (app_class, title)
        self._focus_steam_app_id = steam_app_id
        if self._active:
            self._schedule(self._debounce_ms)

    def set_desktop_state(self, workspace: str | None, keyboard_layout: str | None) -> None:
        if (workspace, keyboard_layout) == (self._workspace, self._keyboard_layout):
            return
        self._workspace, self._keyboard_layout = workspace, keyboard_layout
        if self._active:
            self._schedule(self._debounce_ms)

    def reevaluate(self) -> None:
        """Evaluate the current focus right now (no debounce)."""
        self._reassert = True
        self._cancel_pending()
        if self._active:
            self._evaluate()

    # -- internals --

    @property
    def _active(self) -> bool:
        return self._enabled and self._connected

    def _notify_rules(self) -> None:
        if self._on_rules_changed is not None:
            self._on_rules_changed()

    def _notify_hold(self) -> None:
        if self._on_hold_changed is not None:
            self._on_hold_changed()

    def _leave_released(self) -> None:
        """Nothing else picks a layer after a hold: back to layer 0, unless the
        keyboard has left the held layer by itself."""
        released, self._released = self._released, None
        if released and self._reported == released:
            self._last_sent = 0
            self._send_layer(0)

    def _cancel_held_timer(self) -> None:
        if self._held_timer is not None:
            self._scheduler.cancel(self._held_timer)
            self._held_timer = None

    def _on_held_timeout(self) -> None:
        self._held_timer = None
        log.debug("No key event for %d ms; treating keys as released", self._held_timeout_ms)
        self.key_activity(False)

    def _release_keys(self) -> None:
        self._cancel_held_timer()
        self._keys_held = False
        self._deferred = False

    def _cancel_pending(self) -> None:
        if self._pending is not None:
            self._scheduler.cancel(self._pending)
            self._pending = None

    def _schedule(self, delay_ms: int) -> None:
        self._cancel_pending()

        def fire() -> None:
            self._pending = None
            if self._active:
                self._evaluate()
        self._pending = self._scheduler.schedule(delay_ms, fire)

    def target_for(self, app_class: str, title: str,
                   steam_app_id: str | None = None) -> tuple[AppRule | None, int | None]:
        rule = match_rule(self._rules, app_class, title, steam_app_id,
                          self._workspace, self._keyboard_layout)
        if rule is not None:
            return rule, rule.layer_index
        return None, self._fallback

    def _evaluate(self) -> None:
        if self._held is not None:
            return
        if self._keys_held:
            self._deferred = True        # evaluated again on release (key_activity)
            return
        app_class, title = self._focus or ("", "")
        rule, target = self.target_for(app_class, title, self._focus_steam_app_id)
        if self._focus is None and (rule is None or not rule.match.is_desktop):
            rule = target = None         # focus not known yet: too early for the fallback
        if target is None:
            self._leave_released()
        self._released = None
        if not self._reassert and target == self._last_target:
            return                       # title-only change, same target: keep the user's layer
        self._reassert = False
        self._last_target = target
        if target is None:
            return
        if self.layer_count is not None and not 0 <= target < self.layer_count:
            log.warning("Smart Layers target layer %d doesn't exist (have %d)",
                        target, self.layer_count)
            return
        if target == self._last_sent and target == self._reported:
            return
        self._last_sent = target
        self._send_layer(target)
        if self._on_applied is not None:
            self._on_applied(rule.app_class if rule else "", target)


__all__ = ["APP_ID", "RulesStore", "SmartLayersEngine", "match_rule", "rule_matches",
           "rule_from_json", "rule_to_json", "GLibScheduler", "Scheduler",
           "DEFAULT_LAYOUT_KEY", "default_rules_path", "RuleFileError", "rules_to_file",
           "rules_from_file", "read_rule_file", "write_rule_file"]
