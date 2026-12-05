"""Follows the keyboard's RGB settings by counting its lighting key presses
(SPEC 4.7.1). Lives in the application, so presses count while the Lighting
page or the window is closed.

The firmware never reports its mode, hue, saturation or speed. The user says
once what the keyboard shows (``calibrate``); after that every press of a key
whose effective keycode changes the lights moves the estimate the way the
firmware would (``lighting.step_state``). Estimates are per Oryx layout id
(one keyboard each, in practice) in ``$XDG_STATE_HOME/vibemapp/lighting.json``.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from dataclasses import replace

import gi

gi.require_version("GObject", "2.0")
from gi.repository import GObject  # noqa: E402

from ..backend import lighting  # noqa: E402
from ..backend.lighting import LightingState  # noqa: E402
from ..models import KeyBinding, Layout  # noqa: E402
from ..service import KeyboardService  # noqa: E402
from .hold_actions import tapping_term_for  # noqa: E402
from .transparency import BASE_ONLY, is_transparent, resolve_fallthrough  # noqa: E402

log = logging.getLogger(__name__)
FILE_VERSION = 1


def default_state_path() -> str:
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "vibemapp", "lighting.json")


def effective_binding(layout: Layout, layer_index: int, key_index: int) -> KeyBinding | None:
    """What pressing ``key_index`` on ``layer_index`` does: a transparent key
    falls through to the base layer (the firmware's ``layer_move``)."""
    if not 0 <= layer_index < len(layout.layers):
        layer_index = 0
    layer = layout.layers[layer_index]
    binding = next((k for k in layer.keys if k.index == key_index), None)
    if binding is not None and is_transparent(binding):
        fall = resolve_fallthrough(layout.layers, layer_index, key_index, BASE_ONLY)
        binding = fall.binding if fall is not None else None
    return binding


class LightingTracker(GObject.Object):
    __gtype_name__ = "KmlLightingTracker"
    __gsignals__ = {
        # The estimate or ``following`` changed.
        "changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, service: KeyboardService, path: str | None = None,
                 clock=time.monotonic) -> None:
        super().__init__()
        self.service = service
        # "" keeps everything in memory (tests and screenshot runs).
        self.path = default_state_path() if path is None else path
        self._clock = clock
        self._data = self._load()
        self._layout_id: str | None = None
        # key index -> (time pressed, binding, counted at press)
        self._down: dict[int, tuple[float, KeyBinding | None, bool]] = {}
        self._handlers = [
            service.connect("key-event", self._on_key_event),
            service.connect("layout-loaded", lambda *_a: self._sync_layout()),
            service.connect("disconnected", lambda *_a: self._down.clear()),
        ]
        self._sync_layout()

    def shutdown(self) -> None:
        for handler in self._handlers:
            self.service.disconnect(handler)
        self._handlers = []

    # --- public ------------------------------------------------------------

    @property
    def following(self) -> bool:
        return self._data.get("following") is True

    @following.setter
    def following(self, value: bool) -> None:
        if value != self.following:
            self._data["following"] = bool(value)
            self._save()
            self.emit("changed")

    @property
    def state(self) -> LightingState:
        if self._layout_id is None:
            return LightingState()
        return LightingState.from_json(self._data.get("keyboards", {}).get(self._layout_id))

    @property
    def calibrated(self) -> bool:
        return self.state.mode is not None

    def calibrate(self, **changes) -> None:
        """The user says the keyboard shows this (any of ``LightingState``'s fields)."""
        if self._layout_id is None:
            return
        self._store(replace(self.state, **changes))

    def modes(self) -> int:
        layout = self.service.get_layout()
        states, _unknown = lighting.effect_states(layout.disabled_animations if layout else ())
        return sum(1 for s in states if s.enabled)

    def effect_name(self) -> str | None:
        """The QMK name of the effect the keyboard is believed to run."""
        mode = self.state.mode
        layout = self.service.get_layout()
        if mode is None or layout is None:
            return None
        states, _unknown = lighting.effect_states(layout.disabled_animations)
        return next((s.effect.name for s in states if s.mode == mode), None)

    # --- key presses -------------------------------------------------------

    def _sync_layout(self) -> None:
        layout = self.service.get_layout()
        layout_id = layout.id if layout is not None and layout.id else None
        if layout_id != self._layout_id:
            self._layout_id = layout_id
            self._down.clear()
            self.emit("changed")

    def _binding_now(self, index: int) -> KeyBinding | None:
        layout = self.service.get_layout()
        if layout is None or not layout.layers:
            return None
        return effective_binding(layout, self.service.get_active_layer(), index)

    def _shifted(self, index: int) -> bool:
        """A plain Shift key is held (QMK then reverses lighting keys). Mod-tap
        Shift is left out: whether it's held isn't known at this point."""
        layout = self.service.get_layout()
        if layout is None:
            return False
        for other in self.service.get_pressed_keys():
            if other == index:
                continue
            binding = self._binding_now(other)
            if binding is not None and "Shift" in binding.modifier.split("+"):
                return True
        return False

    def _on_key_event(self, _service: KeyboardService, index: int, pressed: bool) -> None:
        if self._layout_id is None:
            return
        binding = self._binding_now(index)
        if pressed:
            # A key with a hold action sends its tap on release.
            counted = self._tracked(binding) and not (binding and binding.hold_label)
            if counted:
                self._apply(binding, index)
            self._down[index] = (self._clock(), binding, counted)
            return
        down = self._down.pop(index, None)
        if down is None:
            return
        since, at_press, counted = down
        if counted:
            return
        if at_press is not None and at_press.hold_label and self._tracked(at_press):
            layout = self.service.get_layout()
            if (self._clock() - since) * 1000 < tapping_term_for(at_press, layout):
                self._apply(at_press, index)
            return
        # The layer key's change may only have arrived after the press.
        if self._tracked(binding) and not binding.hold_label:
            self._apply(binding, index)

    @staticmethod
    def _tracked(binding: KeyBinding | None) -> bool:
        return binding is not None and binding.tap_code in lighting.TRACKED_KEYCODES

    def _apply(self, binding: KeyBinding, index: int) -> None:
        state = self.state
        new = lighting.step_state(state, binding.tap_code or "", self._shifted(index),
                                  self.modes())
        if new != state:
            self._store(new)

    # --- storage -----------------------------------------------------------

    def _store(self, state: LightingState) -> None:
        if self._layout_id is None:
            return
        self._data.setdefault("keyboards", {})[self._layout_id] = state.to_json()
        self._save()
        self.emit("changed")

    def _load(self) -> dict:
        if not self.path:
            return {"version": FILE_VERSION, "keyboards": {}}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("keyboards", {}), dict):
                return data
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("Can't read %s: %s", self.path, exc)
        return {"version": FILE_VERSION, "keyboards": {}}

    def _save(self) -> None:
        self._data["version"] = FILE_VERSION
        if not self.path:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Can't save %s: %s", self.path, exc)
