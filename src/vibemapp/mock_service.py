"""MockKeyboardService — a simulated ZSA Voyager for UI development.

Selected with ``VIBEMAPP_MOCK=1``. Everything happens on the GLib main loop,
like the real backend. Behaviour can be tuned with environment variables:

``VIBEMAPP_MOCK_SPEED``       time multiplier (default 1.0; 2 = twice as fast)
``VIBEMAPP_MOCK_FOCUS=0``     no simulated focus changes
``VIBEMAPP_MOCK_KEYS=0``      no simulated key presses
``VIBEMAPP_MOCK_HOTPLUG=0``   no simulated unplug/replug cycle
``VIBEMAPP_MOCK_NO_DEVICE=1`` start with nothing plugged in
``VIBEMAPP_MOCK_DENIED=1``    device is listed with ``access_denied`` (udev hint)
``VIBEMAPP_MOCK_NO_ORYX=1``   firmware without Oryx raw HID
``VIBEMAPP_MOCK_NO_HYPRLAND=1`` focus source unavailable
``VIBEMAPP_MOCK_NO_FOCUS_SOURCE=1`` desktop without any focus source (Smart Layers grayed out)
``VIBEMAPP_MOCK_NO_RULES=1``  start without the demo rules
``VIBEMAPP_MOCK_NO_STEAM=1``  Steam not installed (no games)
``VIBEMAPP_MOCK_HEATMAP_SEED=1`` pre-fill 30 days of plausible heatmap counts
``VIBEMAPP_MOCK_LAYOUT_SYNC``  ``LayoutSync`` value once the layout loads
                               (default ``flashed``; ``oryx-newer``, ``not-flashed``)
``VIBEMAPP_MOCK_POINTER``     ``trackpad`` (default), ``trackball`` or ``none``. While
                               ``pointer-tracking`` is on, a looping script of
                               finger moves, taps, scrolls and a click (trackpad)
                               or rolls, wheel and clicks (trackball) plays. The
                               layout lists it as its Navigator (none: no Navigator)
``VIBEMAPP_MOCK_POINTER_SIDE`` ``right`` (default) or ``left``: the Navigator's half
``VIBEMAPP_MOCK_NO_DESKTOP_RULES=1`` no workspaces or keyboard layouts (not Hyprland)

Tests construct it with ``autostart=False`` and drive it through the
``simulate_*`` methods.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
import itertools
import math
import os
import random
import time
from typing import Callable

from gi.repository import Gio, GLib

from .models import (AppRule, DayCount, Device, ErgoReport, LayoutComparison, FocusedWindow, HeatmapApp, HeatmapPeriod, RuleMatch, SteamGame, KeyBinding, KeyboardModel, KeyGeometry,
                     Layer, Layout, LayoutSync, Navigator, PointerActivity, PointerKind,
                     RunningApp)
from .backend import ergo, geometries, layouts
from .backend import pointer as pointermod
from .backend.heatmap import fill_days
from .service import KeyboardService
from .ui.i18n import _
from .ui.rules_model import OWN_APP_CLASS, is_own_app_class, target_layer

MOCK_DEVICE_ID = "mock:/sys/devices/usb3/3-2"
MOCK_LAYOUT_ID = "pXEbA"
MOCK_REVISION_ID = "7a4Jd"


def _env_flag(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.lower() not in ("0", "false", "no", "off")


# --- simulated Voyager --------------------------------------------------------

def voyager_geometry() -> tuple[KeyGeometry, ...]:
    """52 keys: rows interleave left (6) and right (6) halves, thumbs last.

    The real Voyager geometry (``geometries``), put in the mock's key order, so
    mock screenshots look like the app with a real keyboard."""
    oryx = geometries.geometry_for(KeyboardModel.VOYAGER)
    return tuple(replace(oryx[MOCK_TO_ORYX[i]], index=i) for i in range(len(oryx)))


def _mock_to_oryx_index(i: int) -> int:
    """Oryx key index of mock Voyager key ``i``.

    The mock is row-interleaved (row r: 6 left keys then 6 right keys, rows 0-3
    -> 0..47; then left thumbs 48, 49 and right thumbs 50, 51). Oryx is
    half-major: the whole left half (4 rows of 6, then 2 thumbs = 26 keys),
    then the right half. Thumbs keep their order (outer to inner on the left,
    inner to outer on the right in both)."""
    if i >= 48:
        return 24 + (i - 48) if i < 50 else i
    row, rest = divmod(i, 12)
    half, col = divmod(rest, 6)
    return half * 26 + row * 6 + col


MOCK_TO_ORYX: tuple[int, ...] = tuple(_mock_to_oryx_index(i) for i in range(52))
_ORYX_TO_MOCK: dict[int, int] = {o: m for m, o in enumerate(MOCK_TO_ORYX)}


# Oryx keycodes of the mock's tap labels (letters and digits are derived).
_MOCK_CODES: dict[str, str] = {
    "Esc": "KC_ESCAPE", "Tab": "KC_TAB", "⌫": "KC_BSPACE", "Shift": "KC_LSHIFT",
    "Space": "KC_SPACE", "Enter": "KC_ENTER", "-": "KC_MINUS", "\\": "KC_BSLASH",
    ";": "KC_SCOLON", "'": "KC_QUOTE", ",": "KC_COMMA", ".": "KC_DOT", "/": "KC_SLASH",
    "`": "KC_GRAVE", "Æ": "DK_AE", "Ø": "DK_OSTR", "Å": "DK_ARNG",
    "!": "KC_EXLM", "@": "KC_AT", "#": "KC_HASH", "$": "KC_DLR", "%": "KC_PERC",
    "^": "KC_CIRC", "&": "KC_AMPR", "*": "KC_ASTR", "(": "KC_LPRN", ")": "KC_RPRN",
    "{": "KC_LCBR", "}": "KC_RCBR", "[": "KC_LBRACKET", "]": "KC_RBRACKET",
    "|": "KC_PIPE", "~": "KC_TILD", "+": "KC_PLUS", "PgUp": "KC_PGUP", "PgDn": "KC_PGDN",
    "Home": "KC_HOME", "End": "KC_END", "↑": "KC_UP", "↓": "KC_DOWN", "←": "KC_LEFT",
    "→": "KC_RIGHT", "Vol−": "KC_AUDIO_VOL_DOWN", "Vol+": "KC_AUDIO_VOL_UP",
    "Mute": "KC_AUDIO_MUTE", "Prev": "KC_MEDIA_PREV_TRACK", "Play": "KC_MEDIA_PLAY_PAUSE",
    "Next": "KC_MEDIA_NEXT_TRACK", "Reset": "QK_BOOT", "Undo": "PC_UNDO", "Cut": "PC_CUT",
    "Copy": "PC_COPY", "Paste": "PC_PASTE", "Ctrl": "KC_LCTRL", "Alt": "KC_LALT",
    "Super": "KC_LGUI",
}


# Mock labels that are lone modifiers (``KeyBinding.modifier``/``hold_modifier``).
_MOCK_MODIFIERS = frozenset({"Ctrl", "Shift", "Alt", "Super"})


def _mock_modifier(label: str) -> str:
    return label if label in _MOCK_MODIFIERS else ""


def _mock_code(label: str) -> str | None:
    if not label:
        return "KC_NO"
    if label in _MOCK_CODES:
        return _MOCK_CODES[label]
    if len(label) == 1 and label.isascii() and (label.isalpha() or label.isdigit()):
        return "KC_" + label.upper()
    if label[0] == "F" and label[1:].isdigit():
        return "KC_" + label
    return None


def _layer_keys(rows: list[list[object]], thumbs: list[object],
                color: str | None = None,
                blank_transparent: bool = False) -> tuple[KeyBinding, ...]:
    """``rows`` hold 12 entries each (left 6, right 6); an entry is a tap label,
    a ``(tap, hold)`` tuple or a ``dict`` of KeyBinding fields. ``None`` is a
    transparent key (Oryx ▽); with ``blank_transparent`` so is ``""``, otherwise
    ``""`` is a blocked key (KC_NO)."""
    out: list[KeyBinding] = []

    def add(entry: object) -> None:
        idx = len(out)
        if entry is None or (blank_transparent and entry == ""):
            out.append(KeyBinding(idx, transparent=True))
        elif isinstance(entry, dict):
            out.append(KeyBinding(idx, **{"tap_code": _mock_code(entry.get("tap_label", "")),
                                          **entry}))
        elif isinstance(entry, tuple):
            out.append(KeyBinding(idx, tap_label=entry[0], hold_label=entry[1],
                                  color=color, tap_code=_mock_code(entry[0]),
                                  modifier=_mock_modifier(entry[0]),
                                  hold_modifier=_mock_modifier(entry[1])))
        else:
            out.append(KeyBinding(idx, tap_label=str(entry),
                                  color=color if entry else None,
                                  tap_code=_mock_code(str(entry)),
                                  modifier=_mock_modifier(str(entry))))

    for row in rows:
        for entry in row:
            add(entry)
    for entry in thumbs:
        add(entry)
    return tuple(out)


def voyager_layout(navigators: tuple[Navigator, ...] = ()) -> Layout:
    geometry = voyager_geometry()
    base = _layer_keys(
        [["Esc", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-"],
         ["Tab", "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "\\"],
         ["⌫", ("A", "Ctrl"), ("S", "Alt"), ("D", "Super"), ("F", "Shift"), "G",
          "H", ("J", "Shift"), ("K", "Super"), ("L", "Alt"), ("Æ", "Ctrl"), "Ø"],
         ["Shift", "Z", "X",
          {"tap_label": "C", "hold_label": "⌃C", "hold_combo": "Ctrl+C"},
          {"tap_label": "V", "hold_label": "⌃V", "hold_combo": "Ctrl+V"},
          "B", "N", "M", ",", ".", "/", "Shift"]],
        [("Space", "L1"), ("Esc", "L3"), ("Enter", "L2"), "⌫"])
    symbols = _layer_keys(
        [["`", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11"],
         ["", "!", "@", "{", "}", "|", "", "7", "8", "9", "*", "F12"],
         ["", "#", "$", "(", ")", "`", "", "4", "5", "6", "+", ""],
         ["", "%", "^", "[", "]", "~", "&", "1", "2", "3", "\\", ""]],
        ["", "", "", "0"], color="#c64600", blank_transparent=True)
    media_color = "#2190a4"
    media = _layer_keys(
        [["", "", "", "", "", "", "", "", "", "", "", "Reset"],
         ["", {"tap_label": "RGB", "tap_code": "RGB_TOG"},
          {"tap_label": "RGB→", "tap_code": "RGB_MOD"},
          {"tap_label": "Bri−", "tap_code": "RGB_VAD"},
          {"tap_label": "Bri+", "tap_code": "RGB_VAI"}, "", "", {"tap_label": "Vol−",
          "glyph": "audio-volume-low-symbolic", "color": media_color},
          {"tap_label": "Vol+", "glyph": "audio-volume-high-symbolic",
           "color": media_color},
          {"tap_label": "Mute", "glyph": "audio-volume-muted-symbolic",
           "color": media_color}, "", ""],
         ["", "", "", "", "", "", "",
          {"tap_label": "Prev", "glyph": "media-skip-backward-symbolic",
           "color": media_color},
          {"tap_label": "Play", "glyph": "media-playback-start-symbolic",
           "color": media_color},
          {"tap_label": "Next", "glyph": "media-skip-forward-symbolic",
           "color": media_color}, "", ""],
         ["", "", "", "", "", "", "", "☀−", "☀+", "", "", ""]],
        [None, None, None, None])     # blanks above are blocked (KC_NO)
    nav = _layer_keys(
        [["", "", "", "", "", "", "", "", "", "", "", ""],
         ["", "", "", "", "", "", "PgUp", "Home", "↑", "End", "", ""],
         ["", "Ctrl", "Alt", "Super", "Shift", "", "PgDn", "←", "↓", "→", "", ""],
         ["", "Undo", "Cut", "Copy", "Paste", "", "", "", "", "", "", ""]],
        ["", "", "", ""], color="#26a269", blank_transparent=True)
    layers = (
        Layer(0, "Base", None, base),
        Layer(1, "Symbols", "#c64600", symbols),
        Layer(2, "Media", media_color, media),
        Layer(3, "Navigation", "#26a269", nav),
    )
    return Layout(MOCK_LAYOUT_ID, "Albert's Voyager", geometry, layers,
                  revision_id=MOCK_REVISION_ID, navigators=navigators,
                  navigators_known=True, disabled_animations=MOCK_DISABLED_ANIMATIONS)


# A real Voyager layout's Oryx ``disabledAnimations``.
MOCK_DISABLED_ANIMATIONS = (
    "alphaMods", "reactiveCross", "gradientUpDown", "pendulum", "reactiveMulticross",
    "reactiveSplash", "gradientLeftRight", "spinBandSat", "reactiveNexus", "starlightDualHue",
    "spinBandHue", "cyclePinwheel", "rainbowBeacon", "reactiveMultinexus",
    "reactiveSolidSplash", "reactiveSolidMultisplash")


def demo_rules() -> list[AppRule]:
    return [
        AppRule("firefox", "Firefox", 2, title_pattern="YouTube|Spotify",
                icon_name="firefox"),
        AppRule("kitty", "kitty", 1, icon_name="kitty"),
        AppRule("blender", "Blender", 3, icon_name="blender"),
        AppRule("", "All Steam Games", 3, icon_name="input-gaming-symbolic",
                match=RuleMatch.STEAM_GAME),
    ]


MOCK_STEAM_GAMES: tuple[SteamGame, ...] = (
    SteamGame("1086940", "Baldur's Gate 3"),
    SteamGame("570", "Dota 2"),
    SteamGame("1245620", "ELDEN RING"),
    SteamGame("1145360", "Hades"),
    SteamGame("413150", "Stardew Valley"),
)
# Native Linux games are recognised by SteamAppId in their environment, not
# by their class; the mock just knows which classes those are.
_NATIVE_STEAM_CLASSES = {"dota2": "570", "StardewValley": "413150"}


def steam_app_id_for(app_class: str) -> str | None:
    if app_class.startswith("steam_app_"):
        return app_class[len("steam_app_"):] or None
    return _NATIVE_STEAM_CLASSES.get(app_class)


_SEED_GAME = "steam:1245620"
_GAME_KEYS = {"W": 9.0, "A": 7.0, "S": 7.0, "D": 7.0, "E": 4.0, "Q": 3.0, "R": 3.0, "F": 3.0,
              "Space": 6.0, "Shift": 5.0, "Tab": 3.0, "Ctrl": 3.0, "1": 3.0, "2": 3.0,
              "3": 3.0, "4": 3.0, "5": 3.0, "Esc": 2.0}


# English letter frequencies (per mille, the usual corpus tables); Æ and Ø are rare.
# Scaled so E weighs 9, as before.
_ENGLISH_LETTERS: dict[str, float] = {
    "E": 127, "T": 91, "A": 82, "O": 75, "I": 70, "N": 67, "S": 63, "H": 61, "R": 60,
    "D": 43, "L": 40, "C": 28, "U": 28, "M": 24, "W": 24, "F": 22, "G": 20, "Y": 20,
    "P": 19, "B": 15, "V": 10, "K": 8, "J": 2, "X": 2, "Q": 1, "Z": 1, "Æ": 2, "Ø": 2}
_LETTER_SCALE = 9 / 127
# Common English bigrams (relative counts, from the usual corpus tables).
_ENGLISH_BIGRAMS: dict[str, int] = {
    "th": 356, "he": 307, "in": 243, "er": 205, "an": 199, "re": 185, "on": 176, "at": 149,
    "en": 145, "nd": 135, "ti": 134, "es": 134, "or": 128, "te": 120, "of": 117, "ed": 117,
    "is": 113, "it": 112, "al": 109, "ar": 107, "st": 105, "to": 104, "nt": 104, "ng": 95,
    "se": 93, "ha": 93, "as": 87, "ou": 87, "io": 83, "le": 83, "ve": 83, "co": 79, "me": 79,
    "de": 76, "hi": 76, "ri": 73, "ro": 73, "ic": 70, "ne": 69, "ea": 69, "ra": 69, "ce": 65,
    "li": 62, "ch": 60, "ll": 58, "be": 58, "ma": 57, "si": 55, "om": 55, "ur": 54,
}


def _is_letter(label: str) -> bool:
    return len(label) == 1 and label.isalpha()


# (app key, weight profile(tap label, layer) -> relative share of presses)
_SEED_APPS: tuple[tuple[str, Callable[[str, int], float]], ...] = (
    ("firefox", lambda label, layer: (2.2 if _is_letter(label) else 0.8) / (1 + layer)),
    ("code", lambda label, layer: (1.0 if _is_letter(label) else 1.2) * (1.0 + 2.5 * (layer > 0))),
    ("kitty", lambda label, layer: (0.7 if _is_letter(label) else 1.0) * (1.0 + 1.0 * (layer > 0))),
    (_SEED_GAME, lambda label, layer: _GAME_KEYS.get(label, 0.05) / (1 + layer) * 2.5),
)

def _lerp(a: float, b: float, f: float) -> float:
    return a + (b - a) * max(0.0, min(1.0, f))


def _pointer_frame(t: float) -> tuple[list[tuple[float, float]], frozenset[int]]:
    """The mock trackpad at script time ``t`` (s): finger (x, y)s and buttons.

    One loop of ``POINTER_LOOP_S``: a one-finger circle, a tap, two-finger
    scrolls up and down, a two-finger tap, a resting finger that clicks, and a
    move that pauses (IDLE with the finger down) and goes on."""
    if 0.8 <= t < 2.4:                                    # circle
        a = (t - 0.8) / 1.6 * 2 * math.pi
        return [(0.5 + 0.22 * math.cos(a), 0.5 + 0.22 * math.sin(a))], frozenset()
    if 3.0 <= t < 3.08:                                   # tap
        return [(0.56, 0.42)], frozenset()
    if 3.6 <= t < 4.6:                                    # scroll up
        y = _lerp(0.72, 0.3, (t - 3.6) / 1.0)
        return [(0.38, y), (0.62, y + 0.03)], frozenset()
    if 5.0 <= t < 6.0:                                    # scroll down
        y = _lerp(0.3, 0.72, (t - 5.0) / 1.0)
        return [(0.38, y), (0.62, y + 0.03)], frozenset()
    if 6.5 <= t < 6.6:                                    # two-finger tap
        return [(0.4, 0.5), (0.6, 0.52)], frozenset()
    if 7.2 <= t < 8.2:                                    # rest and click
        return [(0.5, 0.62)], frozenset({1}) if 7.5 <= t < 7.7 else frozenset()
    if 8.8 <= t < 10.8:                                   # move, pause, move
        if t < 9.4:
            f = (t - 8.8) / 0.6
        elif t < 10.0:
            f = 1.0
        else:
            f = 1.0 + (t - 10.0) / 0.8
        return [(_lerp(0.25, 0.75, f / 2), 0.4 + 0.12 * math.sin(f * 2))], frozenset()
    return [], frozenset()


def _trackball_frame(t: float) -> tuple[int, int, int, int, frozenset[int]]:
    """The mock trackball at script time ``t``: dx, dy, wheel, pan, buttons."""
    if 0.8 <= t < 2.4:
        a = (t - 0.8) / 1.6 * 2 * math.pi
        return int(6 * math.cos(a)), int(6 * math.sin(a)), 0, 0, frozenset()
    if 3.0 <= t < 3.1:
        return 0, 0, 0, 0, frozenset({1})
    if 3.6 <= t < 4.4:
        return 0, 0, 1 if int(t * 20) % 3 == 0 else 0, 0, frozenset()
    if 5.0 <= t < 5.15:
        return 0, 0, 0, 0, frozenset({2})
    return 0, 0, 0, 0, frozenset()


POINTER_LOOP_S = 11.5
POINTER_TICK_MS = 8        # the Voyager trackpad reports at ~125 Hz


_FOCUS_SCRIPT: tuple[tuple[str, str], ...] = (
    ("kitty", "~/Projects/vibemapp — fish"),
    ("firefox", "GNOME Human Interface Guidelines — Mozilla Firefox"),
    ("blender", "Blender [~/Models/voyager.blend]"),
    ("org.gnome.Nautilus", "Downloads"),
    ("firefox", "Lo-fi beats — YouTube — Mozilla Firefox"),
    ("steam_app_1245620", "ELDEN RING™"),
    ("kitty", "nvim service.py"),
    ("dota2", "Dota 2"),
    ("steam", "Steam"),
)


Key = tuple[int, int]


class MockKeyboardService(KeyboardService):
    __gtype_name__ = "KmlMockKeyboardService"
    PAIR_WINDOW_S = 1.0

    def __init__(self, speed: float | None = None, *, autostart: bool = True,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        super().__init__()
        self._monotonic = monotonic
        self._prev_press: tuple[int, int, float] | None = None
        if speed is None:
            try:
                speed = float(os.environ.get("VIBEMAPP_MOCK_SPEED", "1") or 1)
            except ValueError:
                speed = 1.0
        self._speed = max(speed, 0.01)
        self._timers: set[int] = set()
        self._plugged = False
        self._denied = _env_flag("VIBEMAPP_MOCK_DENIED", False)
        self._oryx = not _env_flag("VIBEMAPP_MOCK_NO_ORYX", False)
        self._focus_supported = not _env_flag("VIBEMAPP_MOCK_NO_FOCUS_SOURCE", False)
        self._focus_available = (self._focus_supported
                                 and not _env_flag("VIBEMAPP_MOCK_NO_HYPRLAND", False))
        self._device: Device | None = None
        self._layout: Layout | None = None
        self._layout_sync = LayoutSync.UNKNOWN
        try:
            self._loaded_sync = LayoutSync(os.environ.get("VIBEMAPP_MOCK_LAYOUT_SYNC") or "flashed")
        except ValueError:
            self._loaded_sync = LayoutSync.FLASHED
        self._active_layer = 0
        self._pressed: set[int] = set()
        self._monitor: str | None = None
        self._focused: tuple[str, str] | None = None
        self._focus_step = 0
        self._last_sent: int | None = None
        self._held: int | None = None
        self._desktop_rules = not _env_flag("VIBEMAPP_MOCK_NO_DESKTOP_RULES", False)
        self._workspace = "1"
        self._keyboard_layout = "English (US)"
        # layout id -> {(iso day, layer, key index): presses}
        self._counts: dict[str, dict[tuple[str, int, int], int]] = {}
        # layout id -> {(iso day, layer, key index, app key): presses}; sums to _counts
        self._app_counts: dict[str, dict[tuple[str, int, int, str], int]] = {}
        self._app_names: dict[str, str] = {}
        # layout id -> {(iso day, first, second, app key or ""): pairs}; total = sum over apps
        self._pair_counts: dict[str, dict[tuple[str, Key, Key, str], int]] = {}
        self._counts_pending = 0
        self._seed_heatmap = _env_flag("VIBEMAPP_MOCK_HEATMAP_SEED", False)
        seed = [] if _env_flag("VIBEMAPP_MOCK_NO_RULES", False) else demo_rules()
        self._rule_sets: dict[str, tuple[list[AppRule], int | None]] = {
            MOCK_LAYOUT_ID: (seed, 0),
        }
        self._rng = random.Random(4)
        self._connecting = False
        kind = (os.environ.get("VIBEMAPP_MOCK_POINTER") or "trackpad").strip().lower()
        self._mock_pointer = {"trackpad": PointerKind.TRACKPAD,
                              "trackball": PointerKind.TRACKBALL}.get(kind)
        side = (os.environ.get("VIBEMAPP_MOCK_POINTER_SIDE") or "right").strip().lower()
        self._mock_pointer_side = side if side in ("left", "right") else "right"
        self._pointer_tick = 0
        self._pointer_clock = 0.0          # script time (s): one report every tick
        self._pointer_prev: list[tuple[float, float]] = []
        self._pointer_buttons: frozenset[int] = frozenset()
        self._touchpad = pointermod.TrackpadInterpreter(pointermod.VOYAGER_TOUCHPAD_DESCRIPTOR)
        self._mouse = pointermod.MouseInterpreter(pointermod.VOYAGER_MOUSE_DESCRIPTOR)
        self.connect("notify::pointer-tracking", lambda *_a: self._update_pointer_script())
        self.connect("notify::smart-layers-enabled", lambda *_a: self._evaluate())
        self.connect("notify::pair-recording", self._clear_prev_press)
        self.connect("notify::heatmap-recording", self._clear_prev_press)
        self.connect("notify::auto-connect", lambda *_a: self._maybe_auto_connect())

        if autostart:
            if not _env_flag("VIBEMAPP_MOCK_NO_DEVICE", False):
                self._after(250, self._plug)
            if self._focus_available:
                self._focused = _FOCUS_SCRIPT[0]
                if _env_flag("VIBEMAPP_MOCK_FOCUS", True):
                    self._every(4500, self._next_focus)
            if _env_flag("VIBEMAPP_MOCK_KEYS", True):
                self._after(700, self._random_key)
            if _env_flag("VIBEMAPP_MOCK_HOTPLUG", True):
                self._every(90_000, self._hotplug_cycle)

    # --- timers ----------------------------------------------------------

    def _ms(self, ms: float) -> int:
        return max(1, int(ms / self._speed))

    def _after(self, ms: float, func: Callable[..., object], *args: object) -> int:
        source_id = 0

        def fire() -> bool:
            self._timers.discard(source_id)
            func(*args)
            return GLib.SOURCE_REMOVE

        source_id = GLib.timeout_add(self._ms(ms), fire)
        self._timers.add(source_id)
        return source_id

    def _every(self, ms: float, func: Callable[[], object]) -> int:
        def fire() -> bool:
            func()
            return GLib.SOURCE_CONTINUE

        source_id = GLib.timeout_add(self._ms(ms), fire)
        self._timers.add(source_id)
        return source_id

    # --- simulation ------------------------------------------------------

    def _make_device(self) -> Device:
        return Device(
            id=MOCK_DEVICE_ID,
            model=KeyboardModel.VOYAGER,
            name="Voyager",
            hidraw_path="/dev/hidraw10",
            firmware_version=f"{MOCK_LAYOUT_ID}/{MOCK_REVISION_ID}" if self._oryx else None,
            layout_id=MOCK_LAYOUT_ID if self._oryx else None,
            revision_id=MOCK_REVISION_ID if self._oryx else None,
            geometry=voyager_geometry(),
            oryx_available=self._oryx,
            access_denied=self._denied,
        )

    def _plug(self) -> None:
        if not self._plugged:
            self._plugged = True
            self.emit("devices-changed")
            self._maybe_auto_connect()

    def _maybe_auto_connect(self) -> None:
        if (self.props.auto_connect and self._plugged and self._device is None
                and not self._connecting and not self._denied):
            self.connect_device(MOCK_DEVICE_ID)

    def _unplug(self) -> None:
        if not self._plugged:
            return
        self._plugged = False
        if self._device is not None:
            self._drop_connection()
        self.emit("devices-changed")

    def _hotplug_cycle(self) -> None:
        if self._plugged:
            self._unplug()
            self._after(4000, self._plug)

    def _next_focus(self) -> None:
        self._focus_step = (self._focus_step + 1) % len(_FOCUS_SCRIPT)
        self.simulate_focus(*_FOCUS_SCRIPT[self._focus_step])

    def _random_key(self) -> None:
        if self._device is not None:
            index = self._rng.randrange(len(self._device.geometry))
            self.simulate_key(index, True)
            self._after(self._rng.uniform(70, 180), self.simulate_key, index, False)
        self._after(self._rng.uniform(180, 900), self._random_key)

    def _clear_prev_press(self, *_args: object) -> None:
        self._prev_press = None

    def _drop_connection(self) -> None:
        self._prev_press = None
        self._device = None
        self._update_pointer_script()
        self.emit("pointer-changed")
        self._layout = None
        self.simulate_layout_sync(LayoutSync.UNKNOWN)
        self._active_layer = 0
        self._pressed.clear()
        self._last_sent = None
        self._set_held(None)
        self.emit("disconnected")

    # --- public simulation hooks (tests) ---------------------------------

    def simulate_layout_sync(self, sync: LayoutSync) -> None:
        if sync != self._layout_sync:
            self._layout_sync = sync
            self.emit("layout-sync-changed")

    def simulate_plug(self) -> None:
        self._plug()

    def simulate_unplug(self) -> None:
        self._unplug()

    def simulate_focus(self, app_class: str, title: str) -> None:
        if not self._focus_available:
            return
        self._focused = (app_class, title)
        self._prev_press = None
        self.emit("focus-changed", app_class, title)
        self._evaluate()

    def simulate_desktop_state(self, workspace: str | None = None,
                               keyboard_layout: str | None = None) -> None:
        """Another workspace or keyboard layout was picked."""
        self._workspace = workspace or self._workspace
        self._keyboard_layout = keyboard_layout or self._keyboard_layout
        self.emit("desktop-state-changed")
        self._evaluate()

    def simulate_focus_source(self, available: bool) -> None:
        """Hyprland appeared or went away."""
        if available != self._focus_available:
            self._focus_available = available
            if not available:
                self._focused = None
            self.emit("focus-source-changed", available)

    def simulate_key(self, index: int, pressed: bool) -> None:
        if self._device is not None:
            if pressed:
                self._pressed.add(index)
            else:
                self._pressed.discard(index)
            self.emit("key-event", index, pressed)
            if pressed:
                self._count_press(index)

    # --- heatmap ---------------------------------------------------------

    @staticmethod
    def _today() -> dt.date:
        return dt.date.today()

    def _count_press(self, index: int) -> None:
        if not self.props.heatmap_recording or self._layout is None:
            return
        counts = self._counts.setdefault(self._layout.id, {})
        key = (self._today().isoformat(), self._active_layer, index)
        counts[key] = counts.get(key, 0) + 1
        app, name = self._heatmap_app()
        if app:
            akey = (*key, app)
            acounts = self._app_counts.setdefault(self._layout.id, {})
            acounts[akey] = acounts.get(akey, 0) + 1
            if name != app:
                self._app_names[app] = name
        self._count_pair(index, app)
        self._schedule_counts_changed()

    def _count_pair(self, index: int, app: str | None) -> None:
        """Pair this press with the previous one if within PAIR_WINDOW_S (like the real service)."""
        if not self.props.pair_recording or self._layout is None:
            self._prev_press = None
            return
        now = self._monotonic()
        prev, self._prev_press = self._prev_press, (self._active_layer, index, now)
        if prev is not None and 0 <= now - prev[2] < self.PAIR_WINDOW_S:
            pairs = self._pair_counts.setdefault(self._layout.id, {})
            key = (self._today().isoformat(), (prev[0], prev[1]),
                   (self._active_layer, index), app or "")
            pairs[key] = pairs.get(key, 0) + 1

    def _heatmap_app(self) -> tuple[str | None, str]:
        window = self.get_focused_window()
        if window is None:
            return None, ""
        if window.steam_app_id:
            key = f"steam:{window.steam_app_id}"
            return key, window.steam_game_name or key
        return window.app_class, window.app_class

    def _schedule_counts_changed(self) -> None:
        if self._counts_pending:
            return

        def fire() -> None:
            self._counts_pending = 0
            self.emit("key-counts-changed")

        # Throttled, like the real backend.
        self._counts_pending = self._after(1000, fire)

    def _seed_counts(self, layout: Layout) -> None:
        """Plausible typing history: home row and thumbs hot, edges cold."""
        rng = random.Random(7)
        split_rng = random.Random(11)    # separate, so the totals are unchanged
        counts = self._counts.setdefault(layout.id, {})
        base = layout.layers[0].keys
        hot = {c: f * _LETTER_SCALE for c, f in _ENGLISH_LETTERS.items()}
        hot.update({"Space": 14, "⌫": 6, "Enter": 4})
        today = self._today()
        for day in range(30):
            date = (today - dt.timedelta(days=day)).isoformat()
            volume = rng.uniform(0.4, 1.2) * (1.6 if day == 0 else 1.0)
            for binding in base:
                weight = hot.get(binding.tap_label, 1 if binding.tap_label else 0)
                n = int(weight * volume * rng.uniform(20, 40))
                if n:
                    counts[(date, 0, binding.index)] = n
                    self._split_seed(layout, date, 0, binding.tap_label, binding.index, n, split_rng)
            for layer in layout.layers[1:]:
                for binding in layer.keys:
                    if binding.tap_label or binding.glyph:
                        n = int(volume * rng.uniform(0, 25) * (4 - layer.index) / 3)
                        if n:
                            counts[(date, layer.index, binding.index)] = n
                            self._split_seed(layout, date, layer.index, binding.tap_label,
                                             binding.index, n, split_rng)
        self._seed_pairs(layout)

    def _seed_pairs(self, layout: Layout) -> None:
        """Bigrams per app and day drawn from that app's key counts: mostly same
        layer, some same-finger pairs (~2%), a few layer switches."""
        rng = random.Random(13)
        fingers = geometries.FINGERS[KeyboardModel.VOYAGER]
        per: dict[tuple[str, str], list[tuple[Key, int]]] = {}
        for (day, layer, key, app), n in sorted(self._app_counts.get(layout.id, {}).items()):
            per.setdefault((day, app), []).append(((layer, key), n))
        pairs = self._pair_counts.setdefault(layout.id, {})
        # Letter pairs follow common English bigrams (so same-finger pairs and the layout
        # comparison behave like real typing); the rest is drawn from the key counts.
        base = {b.tap_label: b.index for b in layout.layers[0].keys if b.tap_label}
        follow: dict[Key, tuple[list[Key], list[int]]] = {}
        for bg, w in _ENGLISH_BIGRAMS.items():
            a, b = bg[0].upper(), bg[1].upper()
            if a in base and b in base:
                ks, ws = follow.setdefault((0, base[a]), ([], []))
                ks.append((0, base[b]))
                ws.append(w)

        def finger(k: Key) -> object:
            return fingers[MOCK_TO_ORYX[k[1]]] if k[1] < len(MOCK_TO_ORYX) else None

        for (day, app), items in sorted(per.items()):
            keys = [k for k, _n in items]
            cum = list(itertools.accumulate(n for _k, n in items))
            by_layer: dict[int, tuple[list[Key], list[int]]] = {}
            for layer in {k[0] for k in keys}:
                sub = [(k, n) for k, n in items if k[0] == layer]
                by_layer[layer] = ([k for k, _n in sub],
                                   list(itertools.accumulate(n for _k, n in sub)))
            for first in rng.choices(keys, cum_weights=cum, k=cum[-1] // 2):
                lkeys, lcum = by_layer[first[0]]
                for _try in range(3):
                    if first in follow and rng.random() < 0.8:
                        ks, ws = follow[first]
                        second = rng.choices(ks, weights=ws)[0]      # an English bigram
                        break
                    if rng.random() < 0.05:
                        second = rng.choices(keys, cum_weights=cum)[0]      # layer switch
                    else:
                        second = rng.choices(lkeys, cum_weights=lcum)[0]
                    if (second == first or finger(second) != finger(first)
                            or rng.random() < 0.3):
                        break                       # redraw most same-finger pairs
                pk = (day, first, second, app)
                pairs[pk] = pairs.get(pk, 0) + 1

    def _split_seed(self, layout: Layout, date: str, layer: int, label: str,
                    index: int, n: int, rng: random.Random) -> None:
        """Split a seeded (day, layer, key) total over the demo apps, summing to ``n``."""
        day_no = (self._today() - dt.date.fromisoformat(date)).days
        weights = []
        for app, profile in _SEED_APPS:
            w = profile(label, layer) * rng.uniform(0.7, 1.3)
            if app == _SEED_GAME and day_no % 3 != 0:
                w = 0.0                        # the game is only played every third day
            weights.append(w)
        total = sum(weights)
        if total <= 0:
            weights, total = [1.0] + [0.0] * (len(weights) - 1), 1.0
        shares = [int(n * w / total) for w in weights]
        shares[weights.index(max(weights))] += n - sum(shares)
        acounts = self._app_counts.setdefault(layout.id, {})
        for (app, _p), share in zip(_SEED_APPS, shares):
            if share:
                acounts[(date, layer, index, app)] = share
        self._app_names[_SEED_GAME] = next(
            g.name for g in MOCK_STEAM_GAMES if g.app_id == _SEED_GAME.split(":")[1])

    def _period_first(self, period: HeatmapPeriod) -> str:
        today = self._today()
        if period == HeatmapPeriod.TODAY:
            first = today
        elif period == HeatmapPeriod.WEEK:
            first = today - dt.timedelta(days=6)
        else:
            first = dt.date.min
        return first.isoformat()

    def get_key_counts(self, period: HeatmapPeriod,
                       layer: int | None = None,
                       app: str | None = None) -> dict[int, int]:
        if self._layout is None:
            return {}
        first_iso = self._period_first(period)
        out: dict[int, int] = {}
        if app is None:
            for (day, layer_index, key), n in self._counts.get(self._layout.id, {}).items():
                if day >= first_iso and (layer is None or layer == layer_index):
                    out[key] = out.get(key, 0) + n
            return out
        for (day, layer_index, key, a), n in self._app_counts.get(self._layout.id, {}).items():
            if a == app and day >= first_iso and (layer is None or layer == layer_index):
                out[key] = out.get(key, 0) + n
        return out

    def get_daily_counts(self, days: int | None = None, layer: int | None = None,
                         app: str | None = None) -> list[DayCount]:
        if self._layout is None:
            return []
        presses: dict[str, int] = {}
        source = self._counts if app is None else self._app_counts
        for key, n in source.get(self._layout.id, {}).items():
            if (app is None or key[3] == app) and (layer is None or key[1] == layer):
                presses[key[0]] = presses.get(key[0], 0) + n
        return fill_days(presses, days, self._today())

    def list_heatmap_apps(self, period: HeatmapPeriod) -> list[HeatmapApp]:
        if self._layout is None:
            return []
        first_iso = self._period_first(period)
        totals: dict[str, int] = {}
        for (day, _l, _k, app), n in self._app_counts.get(self._layout.id, {}).items():
            if day >= first_iso and n > 0:
                totals[app] = totals.get(app, 0) + n
        apps = [HeatmapApp(k, self._app_names.get(k, k), n) for k, n in totals.items()]
        apps.sort(key=lambda a: (-a.presses, a.name.casefold(), a.key))
        return apps

    def _period_pairs(self, period: HeatmapPeriod, app: str | None) -> dict[tuple[Key, Key], int]:
        out: dict[tuple[Key, Key], int] = {}
        if self._layout is None:
            return out
        first_iso = self._period_first(period)
        for (day, a, b, papp), n in self._pair_counts.get(self._layout.id, {}).items():
            if day >= first_iso and (app is None or papp == app):
                out[(a, b)] = out.get((a, b), 0) + n
        return out

    def _oryx_inputs(self, period: HeatmapPeriod, app: str | None):
        """(counts, pairs, geometry, fingers, home keys) in Oryx indices, or None."""
        if self._layout is None or self._device is None:
            return None
        model = self._device.model
        fingers = geometries.FINGERS.get(model)
        if fingers is None:
            return None
        first_iso = self._period_first(period)
        counts: dict[Key, int] = {}
        if app is None:
            for (day, layer, key), n in self._counts.get(self._layout.id, {}).items():
                if day >= first_iso:
                    counts[(layer, key)] = counts.get((layer, key), 0) + n
        else:
            for (day, layer, key, a), n in self._app_counts.get(self._layout.id, {}).items():
                if a == app and day >= first_iso:
                    counts[(layer, key)] = counts.get((layer, key), 0) + n
        # The mock's key order is not Oryx's: score on the real board's indices.
        oryx_counts = {(layer, MOCK_TO_ORYX[key]): n for (layer, key), n in counts.items()
                       if key < len(MOCK_TO_ORYX)}
        oryx_pairs: dict[tuple[Key, Key], int] = {}
        for (a, b), n in self._period_pairs(period, app).items():
            if a[1] < len(MOCK_TO_ORYX) and b[1] < len(MOCK_TO_ORYX):
                pair = ((a[0], MOCK_TO_ORYX[a[1]]), (b[0], MOCK_TO_ORYX[b[1]]))
                oryx_pairs[pair] = oryx_pairs.get(pair, 0) + n
        return (oryx_counts, oryx_pairs, geometries.geometry_for(model), fingers,
                geometries.HOME_KEYS[model])

    @staticmethod
    def _to_mock_key(k: Key) -> Key:
        return (k[0], _ORYX_TO_MOCK[k[1]])

    def get_ergo_report(self, period: HeatmapPeriod,
                        app: str | None = None) -> ErgoReport | None:
        inputs = self._oryx_inputs(period, app)
        if inputs is None:
            return None
        rep = ergo.report(*inputs)
        # Report keys in the mock's own indices, as the contract requires.
        worst = tuple(replace(w, first=self._to_mock_key(w.first),
                              second=self._to_mock_key(w.second))
                      for w in rep.worst_same_finger)
        return replace(rep, worst_same_finger=worst)

    def _oryx_bindings(self, layer: Layer) -> list[KeyBinding]:
        """The layer's bindings re-indexed to Oryx key order, like the counts."""
        return [replace(b, index=MOCK_TO_ORYX[b.index]) for b in layer.keys
                if b.index < len(MOCK_TO_ORYX)]

    def get_layout_comparisons(self, period: HeatmapPeriod,
                               app: str | None = None) -> list[LayoutComparison]:
        inputs = self._oryx_inputs(period, app)
        if inputs is None or not self._layout.layers:
            return []
        return layouts.compare(self._oryx_bindings(self._layout.layers[0]), *inputs)

    def reset_key_counts(self) -> None:
        if self._layout is not None:
            self._pair_counts.pop(self._layout.id, None)
            self._counts.pop(self._layout.id, None)
            self._app_counts.pop(self._layout.id, None)
            self.emit("key-counts-changed")

    def simulate_monitor(self, connector: str) -> None:
        """The compositor focused another monitor."""
        if self._focus_available and connector != self._monitor:
            self._monitor = connector
            self.emit("focused-monitor-changed", connector)

    def simulate_layer(self, index: int) -> None:
        """The user pressed a layer key on the keyboard."""
        if self._device is not None and index != self._active_layer:
            self._active_layer = index
            self.emit("layer-changed", index)

    # --- Smart Layers ----------------------------------------------------

    def _rule_set(self) -> tuple[list[AppRule], int | None]:
        if self._device is None or not self._device.layout_id:
            return [], None
        return self._rule_sets.get(self._device.layout_id, ([], 0))

    def _evaluate(self) -> None:
        if (not self.props.smart_layers_enabled or self._device is None or self._held is not None
                or self._layout is None):
            return
        known = self._focused is not None and not is_own_app_class(self._focused[0])
        app_class, title = self._focused if known else ("", "")
        rules, fallback = self._rule_set()
        target, rule = target_layer(rules, fallback, app_class, title,
                                    steam_app_id_for(app_class), self.get_active_workspace(),
                                    self.get_keyboard_layout())
        if not known and (rule is None or not rule.match.is_desktop):
            return
        if target is None or not 0 <= target < len(self._layout.layers):
            return
        if target == self._active_layer and target == self._last_sent:
            return
        self._last_sent = target
        # Same order as the real keyboard: the switch is applied, then confirmed.
        self.emit("rule-applied", rule.app_class if rule else "", target)
        if target != self._active_layer:
            self._active_layer = target
            self.emit("layer-changed", target)

    # --- KeyboardService: devices ----------------------------------------

    def list_devices(self) -> list[Device]:
        if not self._plugged:
            return []
        return [self._device or self._make_device()]

    def get_connected_device(self) -> Device | None:
        return self._device

    def connect_device(self, device_id: str) -> None:
        if self._connecting or (self._device is not None and self._device.id == device_id):
            return
        self._connecting = True

        def finish() -> None:
            self._connecting = False
            if not self._plugged or device_id != MOCK_DEVICE_ID:
                self.emit("error", _("The keyboard is no longer connected"))
                return
            if self._denied:
                self.emit("error", _("Permission denied opening /dev/hidraw10. "
                                     "Install the udev rules and replug the keyboard."))
                return
            if self._device is not None:
                return
            self._device = self._make_device()
            self._active_layer = 0
            self._last_sent = None
            self.emit("connected", self._device)
            self.emit("pointer-changed")
            self._update_pointer_script()
            self.emit("rules-changed")
            self.emit("layer-changed", 0)

        self._after(350, finish)

    def disconnect_device(self) -> None:
        if self._device is not None:
            self._drop_connection()

    # --- KeyboardService: layout -----------------------------------------

    def load_layout_async(self, device: Device,
                          cancellable: Gio.Cancellable | None,
                          callback: Callable[[Layout | None, str | None], None]) -> None:
        def finish() -> None:
            if cancellable is not None and cancellable.is_cancelled():
                callback(None, _("Cancelled"))
                return
            if self._device is None or self._device.id != device.id:
                callback(None, _("The keyboard is not connected"))
                return
            if not self._device.oryx_available or not self._device.layout_id:
                callback(None, _("This firmware does not report an Oryx layout"))
                return
            self._layout = voyager_layout(self._mock_navigators())
            if self._seed_heatmap and self._layout.id not in self._counts:
                self._seed_counts(self._layout)
            self.emit("layout-loaded", self._layout)
            self.simulate_layout_sync(self._loaded_sync)
            callback(self._layout, None)
            self._evaluate()

        self._after(600, finish)

    def get_layout(self) -> Layout | None:
        return self._layout

    def get_layout_sync(self) -> LayoutSync:
        return self._layout_sync

    def get_active_layer(self) -> int:
        return self._active_layer

    def get_pressed_keys(self) -> set[int]:
        return set(self._pressed)

    def request_layer(self, index: int) -> None:
        if self._device is None:
            self.emit("error", _("No keyboard is connected"))
            return
        if not self._device.oryx_available:
            self.emit("error", _("This keyboard's firmware does not support Oryx"))
            return
        n_layers = len(self._layout.layers) if self._layout else 0
        if not 0 <= index < max(n_layers, 1):
            self.emit("error", _("Layer {index} does not exist").format(index=index))
            return

        def finish() -> None:
            if self._device is not None and index != self._active_layer:
                self._active_layer = index
                self.emit("layer-changed", index)

        self._last_sent = index
        if self._held is not None:
            self._set_held(index)
        self._after(25, finish)

    def get_layer_hold(self) -> int | None:
        return self._held

    def _set_held(self, index: int | None) -> None:
        if index != self._held:
            self._held = index
            self.emit("layer-hold-changed")

    def hold_layer(self, index: int | None) -> None:
        if index is not None:
            if self._device is not None and self._layout is not None \
                    and 0 <= index < len(self._layout.layers):
                self._set_held(index)
            self.request_layer(index)       # also says what's wrong
            return
        released = self._held
        self._set_held(None)
        self._last_sent = None
        self._evaluate()
        if released is not None and self._last_sent is None and self._active_layer == released:
            self.request_layer(0)           # nothing else picks a layer

    # --- KeyboardService: smart layers -----------------------------------

    def get_rules(self) -> list[AppRule]:
        return list(self._rule_set()[0])

    def set_rules(self, rules: list[AppRule]) -> None:
        if self._device is None or not self._device.layout_id:
            self.emit("error", _("Connect a keyboard to edit its rules"))
            return
        _old, fallback = self._rule_set()
        self._rule_sets[self._device.layout_id] = (list(rules), fallback)
        self.emit("rules-changed")
        self._evaluate()

    def get_fallback_layer(self) -> int | None:
        return self._rule_set()[1]

    def set_fallback_layer(self, index: int | None) -> None:
        if self._device is None or not self._device.layout_id:
            self.emit("error", _("Connect a keyboard to edit its rules"))
            return
        rules, _old = self._rule_set()
        self._rule_sets[self._device.layout_id] = (rules, index)
        self.emit("rules-changed")
        self._evaluate()

    def list_running_apps(self) -> list[RunningApp]:
        if not self._focus_available:
            return []
        windows = dict.fromkeys(_FOCUS_SCRIPT + (
            ("org.gnome.TextEditor", "Untitled Document 1"),
            (OWN_APP_CLASS, "Vibemapp")))
        return [RunningApp(app_class, title) for app_class, title in windows]

    def focus_source_available(self) -> bool:
        return self._focus_available

    def focus_source_supported(self) -> bool:
        return self._focus_supported

    def get_focused_window(self) -> FocusedWindow | None:
        if self._focused is None:
            return None
        app_class, title = self._focused
        app_id = steam_app_id_for(app_class)
        name = next((g.name for g in MOCK_STEAM_GAMES if g.app_id == app_id), None)
        return FocusedWindow(app_class, title, pid=4242, steam_app_id=app_id,
                             steam_game_name=name)

    def desktop_rules_supported(self) -> bool:
        return self._desktop_rules

    def get_active_workspace(self) -> str | None:
        return self._workspace if self._desktop_rules else None

    def get_keyboard_layout(self) -> str | None:
        return self._keyboard_layout if self._desktop_rules else None

    def list_workspaces(self) -> list[str]:
        return ["1", "2", "3"] if self._desktop_rules else []

    def list_keyboard_layouts(self) -> list[str]:
        return ["English (US)", "Danish"] if self._desktop_rules else []

    def list_steam_games(self) -> list[SteamGame]:
        if _env_flag("VIBEMAPP_MOCK_NO_STEAM", False):
            return []
        return sorted(MOCK_STEAM_GAMES, key=lambda g: g.name.casefold())

    def get_focused_app(self) -> tuple[str, str] | None:
        return self._focused

    def get_focused_monitor(self) -> str | None:
        return self._monitor if self._focus_available else None

    # --- KeyboardService: pointing device ---------------------------------

    def get_pointer_kind(self) -> PointerKind | None:
        return self._mock_pointer if self._device is not None else None

    def _mock_navigators(self) -> tuple[Navigator, ...]:
        if self._mock_pointer is None:
            return ()
        return (Navigator(self._mock_pointer_side, self._mock_pointer),)

    def simulate_pointer_kind(self, kind: PointerKind | None) -> None:
        """Swap the Navigator. The loaded layout lists the new one (without
        ``layout-loaded``: re-read ``get_layout()`` on ``pointer-changed``)."""
        if kind != self._mock_pointer:
            self._mock_pointer = kind
            if self._layout is not None:
                self._layout = replace(self._layout, navigators=self._mock_navigators())
            self._update_pointer_script()
            if self._device is not None:
                self.emit("pointer-changed")

    def simulate_trackpad(self, fingers: list[tuple[float, float]],
                          buttons: frozenset[int] = frozenset(),
                          now: float | None = None) -> None:
        """Feed one trackpad report (fingers as (x, y) in 0..1) through the
        real interpreter. Ignored unless a trackpad is tracked."""
        if (self._device is None or self._mock_pointer != PointerKind.TRACKPAD
                or not self.props.pointer_tracking):
            return
        if not fingers and not self._pointer_prev and buttons == self._pointer_buttons:
            return                                  # the pad is silent when untouched
        contacts = [(k, x, y, True) for k, (x, y) in enumerate(fingers)]
        contacts += [(k, x, y, False) for k, (x, y) in enumerate(self._pointer_prev)
                     if k >= len(fingers)]
        self._pointer_prev = list(fingers)
        self._pointer_buttons = buttons
        report = pointermod.voyager_trackpad_report(contacts[:2], buttons)
        self._emit_pointer(self._touchpad.feed(report, self._pointer_now(now)))

    def simulate_trackball(self, dx: int, dy: int, wheel: int = 0, pan: int = 0,
                           buttons: frozenset[int] = frozenset(),
                           now: float | None = None) -> None:
        if (self._device is None or self._mock_pointer != PointerKind.TRACKBALL
                or not self.props.pointer_tracking):
            return
        if not (dx or dy or wheel or pan) and buttons == self._pointer_buttons:
            return                                  # nothing to report
        self._pointer_buttons = buttons
        report = bytes([sum(1 << (b - 1) for b in buttons)]) + bytes(
            v & 0xFF for v in (max(-127, min(127, dx)), max(-127, min(127, dy)),
                               wheel, pan))
        self._emit_pointer(self._mouse.feed(report, self._pointer_now(now)))

    def simulate_pointer_poll(self, now: float | None = None) -> None:
        t = self._pointer_now(now)
        self._emit_pointer(self._touchpad.poll(t) + self._mouse.poll(t))

    def _pointer_now(self, now: float | None) -> float:
        return self._pointer_clock if now is None else now

    def _emit_pointer(self, activities: list[PointerActivity]) -> None:
        for activity in activities:
            self.emit("pointer-activity", activity)

    def _update_pointer_script(self) -> None:
        run = (self._device is not None and self._mock_pointer is not None
               and bool(self.props.pointer_tracking))
        if run and not self._pointer_tick:
            self._pointer_tick = GLib.timeout_add(self._ms(POINTER_TICK_MS),
                                                  self._on_pointer_tick)
            self._timers.add(self._pointer_tick)
        elif not run and self._pointer_tick:
            GLib.source_remove(self._pointer_tick)
            self._timers.discard(self._pointer_tick)
            self._pointer_tick = 0
        if not run:
            self._touchpad.reset()
            self._mouse.reset()
            self._pointer_prev = []
            self._pointer_buttons = frozenset()

    def _on_pointer_tick(self) -> bool:
        # Script time advances one report period per tick (the tick runs
        # faster with VIBEMAPP_MOCK_SPEED), so the interpreter sees ~125 Hz.
        self._pointer_clock += POINTER_TICK_MS / 1000.0
        t = self._pointer_clock % POINTER_LOOP_S
        if self._mock_pointer == PointerKind.TRACKPAD:
            fingers, buttons = _pointer_frame(t)
            self.simulate_trackpad(fingers, buttons)
        else:
            dx, dy, wheel, pan, buttons = _trackball_frame(t)
            self.simulate_trackball(dx, dy, wheel, pan, buttons)
        self.simulate_pointer_poll()
        return GLib.SOURCE_CONTINUE

    def shutdown(self) -> None:
        self._pointer_tick = 0
        for source_id in list(self._timers):
            GLib.source_remove(source_id)
        self._timers.clear()
        self._device = None
        self._layout = None
