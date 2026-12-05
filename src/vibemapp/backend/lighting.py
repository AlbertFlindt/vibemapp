"""RGB Matrix animations of ZSA keyboards (SPEC 4.7). Pure, no GTK, no I/O.

What the effects are and how they look comes from ZSA's QMK fork
(github.com/zsa/qmk_firmware, branch ``firmware25``), checked 2026-12-05:

* ``quantum/rgb_matrix/animations/rgb_matrix_effects.inc`` gives the order.
  ``RGB_MOD`` steps through the enabled effects in that order and wraps to
  Solid Color, which has no ``ENABLE_`` guard and is always there. The
  ``zsa/oryx`` module's ``rgb_matrix_kb.inc`` adds one custom effect after
  them (Oryx builds set ``RGB_MATRIX_CUSTOM_KB``; the build log shows only that
  the module is compiled in).
* ``keyboards/zsa/voyager/keyboard.json`` and ``moonlander/reva/keyboard.json``
  turn on every effect (``rgb_matrix.animations``) except Starlight Smooth, and
  give each LED's matrix position, ``x``/``y`` point and flags.
* Oryx turns effects off per layout: the exported ``config.h`` has
  ``#undef ENABLE_RGB_MATRIX_<NAME>``, and the layout's ``revision.config``
  lists them as ``disabledAnimations`` in Oryx's own camelCase names. The 16
  names in ``Effect.oryx`` marked verified were matched against such a
  ``config.h``. The others follow the same pattern and are unverified, so a
  name that matches no effect is reported, not dropped silently.

The renderer is a port of each effect's math (``animations/*_anim.h`` and
``animations/runners/*.h``) with QMK's 8-bit helpers (lib8tion), so the
preview matches the keyboard's colours and timing. It runs on a simulated
firmware frame clock (``FRAME_MS``). Digital Rain counts task ticks, not
milliseconds; its tick length is an estimate (``RAIN_TICK_MS``).
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, replace
from enum import Enum
from typing import Iterable, Sequence

from ..models import KeyboardModel
from . import geometries
from ._i18n import _

# A new render pass starts at most every RGB_MATRIX_LED_FLUSH_LIMIT ms (26 on
# Voyager and Moonlander).
FRAME_MS = 26
# Digital Rain advances once per rgb_matrix_task call. The firmware calls it
# every matrix scan; ~3 ms is an estimate that makes drops fall about as fast
# as on the hardware.
RAIN_TICK_MS = 3
LED_HITS_TO_REMEMBER = 8
LED_FLAG_MODIFIER = 0x01

# QMK defaults (quantum/rgb_matrix/rgb_matrix.h): hue 0, sat 255, speed 127.
DEFAULT_HUE = 0
DEFAULT_SAT = 255
DEFAULT_SPEED = 127


class EffectKind(str, Enum):
    STATIC = "static"        # colours that don't move on their own
    MOVING = "moving"        # animated by time alone
    RANDOM = "random"        # random pixels
    REACTIVE = "reactive"    # lights up from key presses


@dataclass(frozen=True)
class Effect:
    name: str                       # QMK effect name, e.g. "CYCLE_LEFT_RIGHT"
    title: str                      # shown in the UI
    kind: EffectKind
    oryx: tuple[str, ...] = ()      # Oryx ``disabledAnimations`` names
    oryx_verified: bool = False     # ``oryx`` was matched against an Oryx config.h
    optional: bool = True           # False: always compiled in (Solid Color)


def _e(name: str, title: str, kind: EffectKind, oryx: str | tuple[str, ...] = (),
       verified: bool = False) -> Effect:
    return Effect(name, title, kind, (oryx,) if isinstance(oryx, str) else oryx, verified)


S, M, R, K = EffectKind.STATIC, EffectKind.MOVING, EffectKind.RANDOM, EffectKind.REACTIVE

# In firmware enum order (= RGB_MOD order). Titles are translatable labels in
# the HIG's title case; Oryx's own labels aren't known.
EFFECTS: tuple[Effect, ...] = (
    Effect("SOLID_COLOR", _("Solid Colour"), S, optional=False),
    _e("ALPHAS_MODS", _("Alphas and Mods"), S, "alphaMods", True),
    _e("GRADIENT_UP_DOWN", _("Gradient Up Down"), S, "gradientUpDown", True),
    _e("GRADIENT_LEFT_RIGHT", _("Gradient Left Right"), S, "gradientLeftRight", True),
    _e("BREATHING", _("Breathing"), M, "breathing"),
    _e("BAND_SAT", _("Band Saturation"), M, "bandSat"),
    _e("BAND_VAL", _("Band Brightness"), M, ("bandVal", "bandHue")),
    _e("BAND_PINWHEEL_SAT", _("Pinwheel Band Saturation"), M, "spinBandSat", True),
    # Oryx calls the brightness pinwheel "spinBandHue".
    _e("BAND_PINWHEEL_VAL", _("Pinwheel Band Brightness"), M, "spinBandHue", True),
    _e("BAND_SPIRAL_SAT", _("Spiral Band Saturation"), M, ("spiralBandSat", "spiralSat")),
    _e("BAND_SPIRAL_VAL", _("Spiral Band Brightness"), M,
       ("spiralBandHue", "spiralBandVal", "spiralVal")),
    _e("CYCLE_ALL", _("Cycle All"), M, "cycleAll"),
    _e("CYCLE_LEFT_RIGHT", _("Cycle Left Right"), M, "cycleLeftRight"),
    _e("CYCLE_UP_DOWN", _("Cycle Up Down"), M, "cycleUpDown"),
    _e("RAINBOW_MOVING_CHEVRON", _("Rainbow Chevron"), M,
       ("rainbowMovingChevron", "rainbowChevron", "chevron")),
    _e("CYCLE_OUT_IN", _("Cycle Out In"), M, "cycleOutIn"),
    _e("CYCLE_OUT_IN_DUAL", _("Cycle Out In Dual"), M, "cycleOutInDual"),
    _e("CYCLE_PINWHEEL", _("Cycle Pinwheel"), M, "cyclePinwheel", True),
    _e("CYCLE_SPIRAL", _("Cycle Spiral"), M, "cycleSpiral"),
    _e("DUAL_BEACON", _("Dual Beacon"), M, "dualBeacon"),
    _e("RAINBOW_BEACON", _("Rainbow Beacon"), M, "rainbowBeacon", True),
    _e("RAINBOW_PINWHEELS", _("Rainbow Pinwheels"), M, "rainbowPinwheels"),
    _e("FLOWER_BLOOMING", _("Flower Blooming"), M, ("flowerBlooming", "blooming")),
    _e("RAINDROPS", _("Raindrops"), R, "raindrops"),
    _e("JELLYBEAN_RAINDROPS", _("Jellybean Raindrops"), R, ("jellybeanRaindrops", "jellybean")),
    _e("HUE_BREATHING", _("Hue Breathing"), M, ("hueBreathing",)),
    _e("HUE_PENDULUM", _("Hue Pendulum"), M, "pendulum", True),
    _e("HUE_WAVE", _("Hue Wave"), M, ("hueWave", "wave")),
    _e("PIXEL_RAIN", _("Pixel Rain"), R, "pixelRain"),
    _e("PIXEL_FLOW", _("Pixel Flow"), R, "pixelFlow"),
    _e("PIXEL_FRACTAL", _("Pixel Fractal"), R, "pixelFractal"),
    _e("TYPING_HEATMAP", _("Typing Heatmap"), K, ("typingHeatmap", "heatmap")),
    _e("DIGITAL_RAIN", _("Digital Rain"), R, "digitalRain"),
    _e("SOLID_REACTIVE_SIMPLE", _("Reactive Simple"), K, ("reactiveSimple", "reactiveSolidSimple")),
    _e("SOLID_REACTIVE", _("Reactive"), K, ("reactive", "reactiveSolid")),
    _e("SOLID_REACTIVE_WIDE", _("Reactive Wide"), K, "reactiveWide"),
    _e("SOLID_REACTIVE_MULTIWIDE", _("Reactive Multiwide"), K, "reactiveMultiwide"),
    _e("SOLID_REACTIVE_CROSS", _("Reactive Cross"), K, "reactiveCross", True),
    _e("SOLID_REACTIVE_MULTICROSS", _("Reactive Multicross"), K, "reactiveMulticross", True),
    _e("SOLID_REACTIVE_NEXUS", _("Reactive Nexus"), K, "reactiveNexus", True),
    _e("SOLID_REACTIVE_MULTINEXUS", _("Reactive Multinexus"), K, "reactiveMultinexus", True),
    _e("SPLASH", _("Splash"), K, "reactiveSplash", True),
    _e("MULTISPLASH", _("Multisplash"), K, "reactiveMultisplash"),
    _e("SOLID_SPLASH", _("Solid Splash"), K, "reactiveSolidSplash", True),
    _e("SOLID_MULTISPLASH", _("Solid Multisplash"), K, "reactiveSolidMultisplash", True),
    _e("STARLIGHT", _("Starlight"), R, "starlight"),
    _e("STARLIGHT_DUAL_SAT", _("Starlight Dual Saturation"), R, "starlightDualSat"),
    _e("STARLIGHT_DUAL_HUE", _("Starlight Dual Hue"), R, "starlightDualHue", True),
    _e("RIVERFLOW", _("Riverflow"), M, "riverflow"),
    # zsa/qmk_modules oryx/rgb_matrix_kb.inc: a custom effect (Oryx builds set
    # RGB_MATRIX_CUSTOM_KB), so it comes after every core one. It shows the
    # colours a host sets over the Oryx protocol; with none set, the LEDs are off.
    Effect("ORYX_WEBHID", _("Oryx Live Colours"), S, optional=False),
)

EFFECTS_BY_NAME: dict[str, Effect] = {e.name: e for e in EFFECTS}
_BY_ORYX: dict[str, Effect] = {name: e for e in EFFECTS for name in e.oryx}

DESCRIPTIONS: dict[str, str] = {
    "ORYX_WEBHID": _("Colours Oryx sends while it's connected; off otherwise"),
    "SOLID_COLOR": _("Every key in one colour"),
    "ALPHAS_MODS": _("Modifier keys in a second colour"),
    "GRADIENT_UP_DOWN": _("A still rainbow from top to bottom"),
    "GRADIENT_LEFT_RIGHT": _("A still rainbow from left to right"),
    "BREATHING": _("All keys fade in and out"),
    "TYPING_HEATMAP": _("Keys warm up from blue to red as you type"),
    "DIGITAL_RAIN": _("Green drops falling down the keyboard"),
}


# --- Oryx's disabled animations ------------------------------------------------


@dataclass(frozen=True)
class EffectState:
    effect: Effect
    enabled: bool
    mode: int | None     # 1-based position in the RGB_MOD cycle, None when off


def effect_states(disabled: Iterable[str]) -> tuple[tuple[EffectState, ...], tuple[str, ...]]:
    """The firmware's effects with Oryx's ``disabledAnimations`` applied, in
    RGB_MOD order, plus the Oryx names that match no effect."""
    off: set[str] = set()
    unknown: list[str] = []
    for name in disabled:
        effect = _BY_ORYX.get(name)
        if effect is None:
            if name not in unknown:
                unknown.append(name)
        else:
            off.add(effect.name)
    states: list[EffectState] = []
    mode = 0
    for effect in EFFECTS:
        enabled = not effect.optional or effect.name not in off
        if enabled:
            mode += 1
        states.append(EffectState(effect, enabled, mode if enabled else None))
    return tuple(states), tuple(unknown)


# --- LED layouts ------------------------------------------------------------------
#
# (matrix row, matrix col, x, y, flags) in firmware LED order, from the boards'
# keyboard.json ``rgb_matrix.layout``. The Moonlander table is revision A's;
# revision B has the same matrix.

_VOYAGER_LEDS: tuple[tuple[int, int, int, int, int], ...] = (
    (0, 1, 0, 10, 1), (0, 2, 17, 10, 4), (0, 3, 34, 8, 4), (0, 4, 52, 5, 4),
    (0, 5, 69, 8, 4), (0, 6, 86, 10, 4),
    (1, 1, 0, 21, 1), (1, 2, 17, 21, 4), (1, 3, 34, 19, 4), (1, 4, 52, 17, 4),
    (1, 5, 69, 19, 4), (1, 6, 86, 21, 4),
    (2, 1, 0, 32, 1), (2, 2, 17, 32, 4), (2, 3, 34, 30, 4), (2, 4, 52, 28, 4),
    (2, 5, 69, 30, 4), (2, 6, 86, 32, 4),
    (3, 1, 0, 43, 1), (3, 2, 17, 43, 4), (3, 3, 34, 41, 4), (3, 4, 52, 39, 4),
    (3, 5, 69, 41, 4), (4, 4, 86, 43, 4),
    (5, 0, 86, 53, 1), (5, 1, 96, 58, 1),
    (6, 0, 138, 10, 4), (6, 1, 155, 10, 4), (6, 2, 172, 8, 4), (6, 3, 190, 5, 4),
    (6, 4, 207, 8, 4), (6, 5, 224, 10, 1),
    (7, 0, 138, 21, 4), (7, 1, 155, 21, 4), (7, 2, 172, 19, 4), (7, 3, 190, 17, 4),
    (7, 4, 207, 19, 4), (7, 5, 224, 21, 1),
    (8, 0, 138, 32, 4), (8, 1, 155, 32, 4), (8, 2, 172, 30, 4), (8, 3, 190, 28, 4),
    (8, 4, 207, 30, 4), (8, 5, 224, 32, 1),
    (10, 2, 138, 43, 4), (9, 1, 155, 43, 4), (9, 2, 172, 41, 4), (9, 3, 190, 39, 4),
    (9, 4, 207, 41, 4), (9, 5, 224, 43, 1),
    (11, 5, 128, 58, 1), (11, 6, 138, 53, 1),
)

_MOONLANDER_LEDS: tuple[tuple[int, int, int, int, int], ...] = (
    (0, 0, 0, 4, 1), (1, 0, 0, 20, 1), (2, 0, 0, 36, 1), (3, 0, 0, 52, 1), (4, 0, 0, 68, 1),
    (0, 1, 16, 3, 4), (1, 1, 16, 19, 4), (2, 1, 16, 35, 4), (3, 1, 16, 51, 4), (4, 1, 16, 67, 1),
    (0, 2, 32, 1, 4), (1, 2, 32, 17, 4), (2, 2, 32, 33, 4), (3, 2, 32, 49, 4), (4, 2, 32, 65, 1),
    (0, 3, 48, 0, 4), (1, 3, 48, 16, 4), (2, 3, 48, 32, 4), (3, 3, 48, 48, 4), (4, 3, 48, 64, 1),
    (0, 4, 64, 1, 4), (1, 4, 64, 17, 4), (2, 4, 64, 33, 4), (3, 4, 64, 49, 4), (4, 4, 64, 65, 1),
    (0, 5, 80, 3, 4), (1, 5, 80, 19, 4), (2, 5, 80, 35, 4), (3, 5, 80, 51, 4),
    (0, 6, 96, 4, 1), (1, 6, 96, 20, 1), (2, 6, 96, 36, 1),
    (5, 0, 88, 69, 1), (5, 1, 100, 80, 1), (5, 2, 112, 91, 1), (5, 3, 108, 69, 1),
    (6, 6, 240, 4, 1), (7, 6, 240, 20, 1), (8, 6, 240, 36, 1), (9, 6, 240, 52, 1),
    (10, 6, 240, 68, 1),
    (6, 5, 224, 3, 4), (7, 5, 224, 19, 4), (8, 5, 224, 35, 4), (9, 5, 224, 51, 4),
    (10, 5, 224, 67, 1),
    (6, 4, 208, 1, 4), (7, 4, 208, 17, 4), (8, 4, 208, 33, 4), (9, 4, 208, 49, 4),
    (10, 4, 208, 65, 1),
    (6, 3, 192, 0, 4), (7, 3, 192, 16, 4), (8, 3, 192, 32, 4), (9, 3, 192, 48, 4),
    (10, 3, 192, 64, 1),
    (6, 2, 176, 1, 4), (7, 2, 176, 17, 4), (8, 2, 176, 33, 4), (9, 2, 176, 49, 4),
    (10, 2, 176, 65, 1),
    (6, 1, 160, 3, 4), (7, 1, 160, 19, 4), (8, 1, 160, 35, 4), (9, 1, 160, 51, 4),
    (6, 0, 144, 4, 1), (7, 0, 144, 20, 1), (8, 0, 144, 36, 1),
    (11, 6, 152, 69, 1), (11, 5, 140, 80, 1), (11, 4, 128, 91, 1), (11, 3, 132, 69, 1),
)


@dataclass(frozen=True)
class LedLayout:
    model: KeyboardModel
    points: tuple[tuple[int, int], ...]     # per LED, firmware order
    flags: tuple[int, ...]
    matrix: tuple[tuple[int, int], ...]     # (row, col) per LED
    key_of_led: tuple[int, ...]             # Oryx key index per LED
    center: tuple[int, int]
    matrix_rows: int = 12
    matrix_cols: int = 7

    @property
    def count(self) -> int:
        return len(self.points)

    def led_of_key(self, key_index: int) -> int | None:
        try:
            return self.key_of_led.index(key_index)
        except ValueError:
            return None


def _led_layout(model: KeyboardModel, table: Sequence[tuple[int, int, int, int, int]],
                center: tuple[int, int]) -> LedLayout:
    keys = []
    for row, col, *_rest in table:
        index = geometries.matrix_to_index(model, row, col)
        if index is None:
            raise ValueError(f"{model.value}: LED at matrix ({row}, {col}) has no key")
        keys.append(index)
    return LedLayout(model=model,
                     points=tuple((x, y) for _r, _c, x, y, _f in table),
                     flags=tuple(f for *_rest, f in table),
                     matrix=tuple((r, c) for r, c, *_rest in table),
                     key_of_led=tuple(keys), center=center)


# The Moonlander sets rgb_matrix.center_point; the Voyager uses QMK's default.
LED_LAYOUTS: dict[KeyboardModel, LedLayout] = {
    KeyboardModel.VOYAGER: _led_layout(KeyboardModel.VOYAGER, _VOYAGER_LEDS, (112, 32)),
    KeyboardModel.MOONLANDER: _led_layout(KeyboardModel.MOONLANDER, _MOONLANDER_LEDS, (120, 36)),
}


def led_layout_for(model: KeyboardModel | None) -> LedLayout | None:
    return LED_LAYOUTS.get(model) if model is not None else None


# --- lib8tion ------------------------------------------------------------------------

_B_M16 = (0, 49, 49, 41, 90, 27, 117, 10)


def u8(x: int) -> int:
    return x & 0xFF


def i8(x: int) -> int:
    x &= 0xFF
    return x - 256 if x > 127 else x


def scale8(i: int, scale: int) -> int:
    # QMK builds lib8tion with FASTLED_SCALE8_FIXED.
    return (u8(i) * (1 + u8(scale))) >> 8


def scale16by8(i: int, scale: int) -> int:
    return ((i & 0xFFFF) * (1 + u8(scale))) >> 8


def qadd8(a: int, b: int) -> int:
    return min(u8(a) + u8(b), 255)


def qsub8(a: int, b: int) -> int:
    return max(u8(a) - u8(b), 0)


def abs8(x: int) -> int:
    return u8(abs(i8(x)))


def sin8(theta: int) -> int:
    theta = u8(theta)
    offset = theta
    if theta & 0x40:
        offset = 255 - offset
    offset &= 0x3F
    secoffset = offset & 0x0F
    if theta & 0x40:
        secoffset += 1
    section = offset >> 4
    b, m16 = _B_M16[section * 2], _B_M16[section * 2 + 1]
    y = i8(((m16 * secoffset) >> 4) + b)
    if theta & 0x80:
        y = -y
    return u8(y + 128)


def cos8(theta: int) -> int:
    return sin8(u8(theta) + 64)


def _cdiv(a: int, b: int) -> int:
    """C integer division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def atan2_8(dy: int, dx: int) -> int:
    if dy == 0:
        return 0 if dx >= 0 else 128
    abs_y = abs(dy)
    if dx >= 0:
        a = 32 - _cdiv(32 * (dx - abs_y), dx + abs_y)
    else:
        a = 96 - _cdiv(32 * (dx + abs_y), abs_y - dx)
    a = i8(a)
    return u8(-a) if dy < 0 else u8(a)


def sqrt16(x: int) -> int:
    # Takes a uint16_t: a larger sum (the Moonlander's far corners) wraps.
    return min(math.isqrt(x & 0xFFFF), 255)


def hsv_to_rgb(h: int, s: int, v: int) -> tuple[int, int, int]:
    """quantum/color.c ``hsv_to_rgb`` (no CIE curve)."""
    h, s, v = u8(h), u8(s), u8(v)
    if s == 0:
        return v, v, v
    region = h * 6 // 255
    remainder = (h * 2 - region * 85) * 3
    p = (v * (255 - s)) >> 8
    q = (v * (255 - ((s * remainder) >> 8))) >> 8
    t = (v * (255 - ((s * (255 - remainder)) >> 8))) >> 8
    if region in (0, 6):
        return v, t, p
    if region == 1:
        return q, v, p
    if region == 2:
        return p, v, t
    if region == 3:
        return p, q, v
    if region == 4:
        return t, p, v
    return v, p, q


def _ring(tick: int, dist: int) -> int:
    """``uint16_t effect = tick - dist`` capped at 255, as the splash effects
    do it: before the ring reaches an LED the difference wraps, so it stays dark."""
    return min((tick - dist) & 0xFFFF, 255)


# --- renderer ------------------------------------------------------------------------

RGB = tuple[int, int, int]
_BLACK: RGB = (0, 0, 0)


@dataclass
class _Hit:
    led: int
    x: int
    y: int
    time: int       # firmware ms of the press


class EffectRenderer:
    """Computes the LED colours of one effect on one board.

    ``advance(now_ms)`` runs the simulated firmware up to ``now_ms`` and returns
    True when the colours changed; ``colors`` holds them per LED (firmware
    order), ``key_colors()`` per Oryx key index. ``press(key_index, now_ms)``
    is a key press for the reactive effects and the typing heatmap.
    Brightness is always full: the preview shows colours, not the board's
    brightness setting.
    """

    def __init__(self, leds: LedLayout, effect: str = "SOLID_COLOR",
                 rng: random.Random | None = None) -> None:
        self.leds = leds
        self.hue = DEFAULT_HUE
        self.sat = DEFAULT_SAT
        self.val = 255
        self.speed = DEFAULT_SPEED
        self._rng = rng or random.Random()
        self.colors: list[RGB] = [_BLACK] * leds.count
        self._hits: deque[_Hit] = deque(maxlen=LED_HITS_TO_REMEMBER)
        self._now = 0
        self._next_frame = 0
        self.effect = EFFECTS_BY_NAME["SOLID_COLOR"]
        self.set_effect(effect)

    # --- public -------------------------------------------------------------

    def set_effect(self, name: str) -> None:
        self.effect = EFFECTS_BY_NAME[name]
        self._init = True
        self._state: dict[str, object] = {}
        self._heat = [0] * self.leds.count
        self._fb: list[list[int]] = [[0] * self.leds.matrix_cols
                                     for _ in range(self.leds.matrix_rows)]
        self.colors = [_BLACK] * self.leds.count
        self._next_frame = self._now

    def press(self, key_index: int, now_ms: int) -> None:
        led = self.leds.led_of_key(key_index)
        if led is None:
            return
        x, y = self.leds.points[led]
        self._hits.append(_Hit(led, x, y, now_ms))
        if self.effect.name == "TYPING_HEATMAP":
            self._heatmap_press(led)

    def key_colors(self) -> dict[int, RGB]:
        return {self.leds.key_of_led[i]: c for i, c in enumerate(self.colors)}

    def advance(self, now_ms: int) -> bool:
        if now_ms < self._now:            # clock went back: restart the effect
            self._now = now_ms
            self._next_frame = now_ms
        self._now = now_ms
        if now_ms < self._next_frame:
            return False
        # Don't replay long gaps (window hidden): at most ~1 s of frames.
        if now_ms - self._next_frame > 40 * FRAME_MS:
            self._next_frame = now_ms - 40 * FRAME_MS
        while self._next_frame <= now_ms:
            self._frame(self._next_frame)
            self._next_frame += FRAME_MS
        return True

    # --- frame --------------------------------------------------------------

    def _frame(self, t: int) -> None:
        handler = getattr(self, "_fx_" + self.effect.name.lower(), None)
        if handler is not None:
            handler(t)
        else:
            self._run_hsv(t)
        self._init = False

    def _base(self) -> tuple[int, int, int]:
        return self.hue, self.sat, self.val

    def _set_all(self, fn) -> None:
        self.colors = [hsv_to_rgb(*fn(i)) for i in range(self.leds.count)]

    def _run_hsv(self, t: int) -> None:
        """Effects whose colour is a pure function of the LED and the time."""
        name = self.effect.name
        h0, s0, v0 = self._base()
        speed = self.speed
        cx, cy = self.leds.center
        points = self.leds.points
        time_i = u8(scale16by8(t, qadd8(speed // 4, 1)))
        time_d = u8(scale16by8(t, speed // 2))
        time_sc = scale16by8(t, speed // 4)
        cos_v = cos8(time_sc) - 128
        sin_v = sin8(time_sc) - 128

        def f(i: int) -> tuple[int, int, int]:
            x, y = points[i]
            dx, dy = x - cx, y - cy
            h, s, v = h0, s0, v0
            if name == "SOLID_COLOR":
                pass
            elif name == "ALPHAS_MODS":
                if self.leds.flags[i] & LED_FLAG_MODIFIER:
                    h = h0 + speed
            elif name == "GRADIENT_UP_DOWN":
                h = h0 + scale8(64, speed) * (y >> 4)
            elif name == "GRADIENT_LEFT_RIGHT":
                h = h0 + ((scale8(64, speed) * x) >> 5)
            elif name == "BREATHING":
                v = scale8(u8(abs8(sin8(time_i // 2) - 128) * 2), v0)
            elif name in ("BAND_SAT", "BAND_VAL"):
                base = s0 if name == "BAND_SAT" else v0
                n = base - abs(scale8(x, 228) + 28 - time_i) * 8
                out = scale8(max(n, 0), base)
                s, v = (out, v) if name == "BAND_SAT" else (s, out)
            elif name in ("BAND_PINWHEEL_SAT", "BAND_PINWHEEL_VAL"):
                base = s0 if name.endswith("SAT") else v0
                out = scale8(u8(base - time_d - atan2_8(dy, dx) * 3), base)
                s, v = (out, v) if name.endswith("SAT") else (s, out)
            elif name in ("BAND_SPIRAL_SAT", "BAND_SPIRAL_VAL"):
                base = s0 if name.endswith("SAT") else v0
                dist = sqrt16(dx * dx + dy * dy)
                out = scale8(u8(base + dist - time_d - atan2_8(dy, dx)), base)
                s, v = (out, v) if name.endswith("SAT") else (s, out)
            elif name == "CYCLE_ALL":
                h = time_i
            elif name == "CYCLE_LEFT_RIGHT":
                h = x - time_i
            elif name == "CYCLE_UP_DOWN":
                h = y - time_i
            elif name == "RAINBOW_MOVING_CHEVRON":
                h = h0 + abs8(y - cy) + (x - time_i)
            elif name == "CYCLE_OUT_IN":
                h = 3 * sqrt16(dx * dx + dy * dy) // 2 + time_d
            elif name == "CYCLE_OUT_IN_DUAL":
                ddx = (cx // 2) - abs8(dx)
                h = 3 * sqrt16(ddx * ddx + dy * dy) + time_d
            elif name == "CYCLE_PINWHEEL":
                h = atan2_8(dy, dx) + time_d
            elif name == "CYCLE_SPIRAL":
                h = sqrt16(dx * dx + dy * dy) - time_d - atan2_8(dy, dx)
            elif name in ("DUAL_BEACON", "RAINBOW_BEACON", "RAINBOW_PINWHEELS"):
                # The runner passes cos where the effect's parameter says sin
                # (and the other way round); kept as the firmware does it.
                p_sin, p_cos = i8(cos_v), i8(sin_v)
                if name == "DUAL_BEACON":
                    h = h0 + _cdiv(dy * p_cos + dx * p_sin, 128)
                elif name == "RAINBOW_BEACON":
                    h = h0 + _cdiv(dy * 2 * p_cos + dx * 2 * p_sin, 128)
                else:
                    h = h0 + _cdiv(dy * 3 * p_cos + (56 - abs8(dx)) * 3 * p_sin, 128)
            elif name == "HUE_BREATHING":
                h = h0 + scale8(u8(abs8(sin8(time_i // 2) - 128) * 2), 12)
            elif name == "HUE_PENDULUM":
                h = h0 + scale8(u8(abs8(sin8(time_i) + x - 128) * 2), 12)
            elif name == "HUE_WAVE":
                h = h0 + scale8(abs8(x - time_i), 24)
            return h, s, v

        self._set_all(f)

    def _fx_oryx_webhid(self, t: int) -> None:
        # No host sets colours in the preview: every LED is off.
        self.colors = [_BLACK] * self.leds.count

    # --- moving effects with their own runner ---------------------------------

    def _fx_flower_blooming(self, t: int) -> None:
        time = u8(scale16by8(t, qadd8(self.speed // 10, 1)))
        cy = self.leds.center[1]
        out = []
        for x, y in self.leds.points:
            if y > cy:
                r, g, b = hsv_to_rgb(x * 3 - y * 3 + time, self.sat, self.val)
                out.append((b, g, r))           # the firmware writes BGR here
            else:
                out.append(hsv_to_rgb(x * 3 - y * 3 - time, self.sat, self.val))
        self.colors = out

    def _fx_riverflow(self, t: int) -> None:
        def f(i: int) -> tuple[int, int, int]:
            time = u8(scale16by8(t + i * 315, self.speed // 8))
            return self.hue, self.sat, scale8(u8(abs8(sin8(time) - 128) * 2), self.val)
        self._set_all(f)

    # --- random effects -------------------------------------------------------

    def _crossings(self, t: int, scale: int, every: int) -> int:
        """How often ``scale16by8(time, scale) % every == 0`` became true since
        the last frame (the firmware checks it on every task call)."""
        key = f"cross{every}"
        now = scale16by8(t, scale)
        last = self._state.get(key)
        self._state[key] = now
        if last is None or now <= last:      # type: ignore[operator]
            return 0
        return now // every - last // every   # type: ignore[operator]

    def _fx_raindrops(self, t: int) -> None:
        def color(_i: int) -> RGB:
            h = self.hue
            delta = _cdiv((h + 180) % 360 - h, 4)
            if delta > 127:
                delta -= 256
            elif delta < -127:
                delta += 256
            return hsv_to_rgb(h + delta * (self._rng.randrange(256) & 0x03), self.sat, self.val)

        if self._init:
            self.colors = [color(i) for i in range(self.leds.count)]
            self._crossings(t, qadd8(self.speed, 16), 10)
            return
        for _ in range(self._crossings(t, qadd8(self.speed, 16), 10)):
            i = self._rng.randrange(self.leds.count)
            self.colors[i] = color(i)

    def _fx_jellybean_raindrops(self, t: int) -> None:
        def color() -> RGB:
            return hsv_to_rgb(self._rng.randrange(256), self._rng.randrange(127, 256), self.val)

        if self._init:
            self.colors = [color() for _ in range(self.leds.count)]
            self._crossings(t, qadd8(self.speed, 16), 5)
            return
        for _ in range(self._crossings(t, qadd8(self.speed, 16), 5)):
            self.colors[self._rng.randrange(self.leds.count)] = color()

    def _starlight(self, t: int, dual: str | None) -> None:
        def color() -> RGB:
            time = scale16by8(t, self.speed // 8)
            h, s = self.hue, self.sat
            if dual == "sat":
                s = s + self._rng.randrange(31)
            elif dual == "hue":
                h = h + self._rng.randrange(31)
            v = scale8(u8(abs8(sin8(time) - 128) * 2), self.val)
            return hsv_to_rgb(h, u8(s), v)

        if self._init:
            self.colors = [color() for _ in range(self.leds.count)]
            self._crossings(t, qadd8(self.speed, 5), 5)
            return
        for _ in range(self._crossings(t, qadd8(self.speed, 5), 5)):
            self.colors[self._rng.randrange(self.leds.count)] = color()

    def _fx_starlight(self, t: int) -> None:
        self._starlight(t, None)

    def _fx_starlight_dual_sat(self, t: int) -> None:
        self._starlight(t, "sat")

    def _fx_starlight_dual_hue(self, t: int) -> None:
        self._starlight(t, "hue")

    def _random_pixel(self) -> RGB:
        if self._rng.randrange(256) & 2:
            return _BLACK
        return hsv_to_rgb(self._rng.randrange(256), self._rng.randrange(127, 256), self.val)

    def _fx_pixel_rain(self, t: int) -> None:
        last = self._state.get("timer")
        if last is None or t - last > 320 - self.speed:     # type: ignore[operator]
            self._state["timer"] = t
            self.colors[self._rng.randrange(self.leds.count)] = self._random_pixel()

    def _interval(self) -> int:
        return 3000 // scale16by8(qadd8(self.speed, 16), 16)

    def _fx_pixel_flow(self, t: int) -> None:
        if self._init:                                      # a strip of random pixels
            self._state["led"] = [self._random_pixel() for _ in range(self.leds.count)]
        state: list[RGB] = self._state["led"]               # type: ignore[assignment]
        if t < self._state.get("wait", 0):                   # type: ignore[operator]
            return
        self.colors = list(state)
        state[:-1] = state[1:]
        state[-1] = self._random_pixel()
        self._state["wait"] = t + self._interval()

    def _fx_pixel_fractal(self, t: int) -> None:
        rows, cols = self.leds.matrix_rows, self.leds.matrix_cols
        mid = max(cols // 2, 1)
        led: list[list[bool]] = self._state.setdefault(       # type: ignore[assignment]
            "led", [[False] * mid for _ in range(rows)])
        if t <= self._state.get("wait", -1):                  # type: ignore[operator]
            return
        by_matrix = {m: i for i, m in enumerate(self.leds.matrix)}
        on = hsv_to_rgb(*self._base())

        def put(row: int, col: int, lit: bool) -> None:
            i = by_matrix.get((row, col))
            if i is not None:
                self.colors[i] = on if lit else _BLACK

        for h in range(rows):
            for col in range(mid - 1):
                put(h, col, led[h][col])
                put(h, cols - 1 - col, led[h][col])
                led[h][col] = led[h][col + 1]
            put(h, mid - 1, led[h][mid - 1])
            put(h, cols - mid, led[h][mid - 1])
            led[h][mid - 1] = not (self._rng.randrange(256) & 3)
        self._state["wait"] = t + self._interval()

    def _fx_digital_rain(self, t: int) -> None:
        if self._init:
            self._state.update(drop=0, decay=0, tick=t)
        last = self._state["tick"]
        ticks = max((t - last) // RAIN_TICK_MS, 0)          # type: ignore[operator]
        self._state["tick"] = last + ticks * RAIN_TICK_MS    # type: ignore[operator]
        for _ in range(min(ticks, 400)):
            self._rain_tick()
        self._rain_paint()

    def _rain_tick(self) -> None:
        fb, rows, cols = self._fb, self.leds.matrix_rows, self.leds.matrix_cols
        max_i = max(self.val, 1)
        decay_ticks = 0xFF // max_i
        self._state["decay"] = self._state["decay"] + 1      # type: ignore[operator]
        decay = self._state["decay"]
        drop = self._state["drop"]
        for col in range(cols):
            for row in range(rows):
                if row == 0 and drop == 0 and self._rng.random() < 1 / 24:
                    fb[row][col] = max_i
                elif 0 < fb[row][col] < max_i and decay == decay_ticks:
                    fb[row][col] -= 1
        if decay == decay_ticks:
            self._state["decay"] = 0
        drop = drop + 1                                      # type: ignore[operator]
        if drop > 28:
            drop = 0
            for row in range(rows - 1, 0, -1):
                for col in range(cols):
                    if row == rows - 1 and fb[row][col] == max_i:
                        fb[row][col] -= 1
                    if fb[row - 1][col] == max_i:
                        fb[row - 1][col] -= 1
                        fb[row][col] = max_i
        self._state["drop"] = drop

    def _rain_paint(self) -> None:
        max_i = max(self.val, 1)
        green = max((max_i * 3) >> 2, 1)
        boost_max = (max_i * 3) >> 2
        out = []
        for row, col in self.leds.matrix:
            value = self._fb[row][col]
            if value > green:
                boost = boost_max * (value - green) // max(max_i - green, 1)
                out.append((u8(boost), max_i, u8(boost)))
            else:
                out.append((0, min(max_i * value // green, 255), 0))
        self.colors = out

    # --- key-reactive effects -------------------------------------------------

    def _live_hits(self, t: int) -> list[tuple[_Hit, int]]:
        """Remembered presses with their age (firmware ``tick``), oldest first.
        A press older than 65535 ms is forgotten, as in the firmware."""
        if any(t - hit.time > 0xFFFF for hit in self._hits):
            self._hits = deque((h for h in self._hits if t - h.time <= 0xFFFF),
                               maxlen=LED_HITS_TO_REMEMBER)
        # A press after this frame (frames catch up to "now") isn't there yet.
        return [(hit, t - hit.time) for hit in self._hits if t >= hit.time]

    def _reactive(self, t: int, fn) -> None:
        hits = self._live_hits(t)
        max_tick = 65535 // qadd8(self.speed, 1)

        def f(i: int) -> tuple[int, int, int]:
            tick = max_tick
            for hit, age in reversed(hits):
                if hit.led == i and age < tick:
                    tick = age
                    break
            offset = scale16by8(tick, qadd8(self.speed, 1))
            return fn(offset)
        self._set_all(f)

    def _fx_solid_reactive_simple(self, t: int) -> None:
        self._reactive(t, lambda off: (self.hue, self.sat, scale8(u8(257 - off), self.val)))

    def _fx_solid_reactive(self, t: int) -> None:
        self._reactive(t, lambda off: (self.hue + scale8(u8(255 - off), 64), self.sat, self.val))

    def _splash(self, t: int, multi: bool, fn) -> None:
        hits = self._live_hits(t)
        if not multi:
            hits = hits[-1:]

        def f(i: int) -> tuple[int, int, int]:
            x, y = self.leds.points[i]
            h, s, v = self.hue, self.sat, 0
            for hit, age in hits:
                dx, dy = x - hit.x, y - hit.y
                dist = sqrt16(dx * dx + dy * dy)
                tick = scale16by8(age, qadd8(self.speed, 1))
                h, v = fn(h, v, dx, dy, dist, tick)
            return h, s, scale8(v, self.val)
        self._set_all(f)

    @staticmethod
    def _wide(h: int, v: int, dx: int, dy: int, dist: int, tick: int) -> tuple[int, int]:
        effect = min(tick + dist * 5, 255)
        return h, qadd8(v, 255 - effect)

    @staticmethod
    def _cross(h: int, v: int, dx: int, dy: int, dist: int, tick: int) -> tuple[int, int]:
        effect = tick + dist
        ax, ay = min(abs(dx) * 16, 255), min(abs(dy) * 16, 255)
        effect = min(effect + (ay if ax > ay else ax), 255)
        return h, qadd8(v, 255 - effect)

    def _nexus(self, h: int, v: int, dx: int, dy: int, dist: int, tick: int) -> tuple[int, int]:
        effect = _ring(tick, dist)
        if dist > 72:
            effect = 255
        if (dx > 8 or dx < -8) and (dy > 8 or dy < -8):
            effect = 255
        return self.hue + _cdiv(dy, 4), qadd8(v, 255 - effect)

    @staticmethod
    def _splash_math(h: int, v: int, dx: int, dy: int, dist: int, tick: int) -> tuple[int, int]:
        effect = _ring(tick, dist)
        return h + effect, qadd8(v, 255 - effect)

    @staticmethod
    def _solid_splash_math(h: int, v: int, dx: int, dy: int, dist: int,
                           tick: int) -> tuple[int, int]:
        effect = _ring(tick, dist)
        return h, qadd8(v, 255 - effect)

    def _fx_solid_reactive_wide(self, t: int) -> None:
        self._splash(t, False, self._wide)

    def _fx_solid_reactive_multiwide(self, t: int) -> None:
        self._splash(t, True, self._wide)

    def _fx_solid_reactive_cross(self, t: int) -> None:
        self._splash(t, False, self._cross)

    def _fx_solid_reactive_multicross(self, t: int) -> None:
        self._splash(t, True, self._cross)

    def _fx_solid_reactive_nexus(self, t: int) -> None:
        self._splash(t, False, self._nexus)

    def _fx_solid_reactive_multinexus(self, t: int) -> None:
        self._splash(t, True, self._nexus)

    def _fx_splash(self, t: int) -> None:
        self._splash(t, False, self._splash_math)

    def _fx_multisplash(self, t: int) -> None:
        self._splash(t, True, self._splash_math)

    def _fx_solid_splash(self, t: int) -> None:
        self._splash(t, False, self._solid_splash_math)

    def _fx_solid_multisplash(self, t: int) -> None:
        self._splash(t, True, self._solid_splash_math)

    # --- typing heatmap -------------------------------------------------------

    def _heatmap_press(self, led: int) -> None:
        heat = self._heat
        heat[led] = qadd8(heat[led], 32)
        x0, y0 = self.leds.points[led]
        for i, (x, y) in enumerate(self.leds.points):
            if i == led:
                continue
            ddx, ddy = x0 - x, y0 - y                 # int16_t in the firmware
            dist = sqrt16(ddx * ddx + ddy * ddy)
            if dist <= 40:
                heat[i] = qadd8(heat[i], min(qsub8(40, dist), 16))

    def _fx_typing_heatmap(self, t: int) -> None:
        # Each render pass paints, then cools every key by one if 25 ms passed
        # since the last cooling (the timer restarts then, so one step a frame).
        # After a gap advance() didn't replay, a step for each frame missed.
        last = self._state.setdefault("decay", t)
        elapsed = t - last                                    # type: ignore[operator]
        steps = min(max(elapsed // FRAME_MS, 1), 255) if elapsed >= 25 else 0
        if steps:
            self._state["decay"] = t
        self.colors = [hsv_to_rgb(170 - qsub8(h, 85), self.sat,
                                  scale8((qadd8(170, h) - 170) * 3, self.val))
                       for h in self._heat]
        if steps:
            self._heat = [qsub8(h, steps) for h in self._heat]


# --- following the keyboard ----------------------------------------------------------
#
# The firmware keeps mode, hue, saturation and speed in EEPROM and never reports
# them, so they are estimated: start from what the user says the keyboard shows,
# then apply every lighting key press as the firmware would (process_rgb.c:
# Shift reverses each key; steps from rgb_matrix.h; RGB_TOG on ZSA boards only
# switches the LED flags, voyager.c / moonlander.c).

HUE_STEP = 8
SAT_STEP = 16
SPD_STEP = 16

_FORWARD = {"RGB_MOD", "RGB_MODE_FORWARD", "RM_NEXT"}
_REVERSE = {"RGB_RMOD", "RGB_MODE_REVERSE", "RM_PREV"}
_STEPS: dict[str, tuple[str, int]] = {
    "RGB_HUI": ("hue", HUE_STEP), "RM_HUEU": ("hue", HUE_STEP),
    "RGB_HUD": ("hue", -HUE_STEP), "RM_HUED": ("hue", -HUE_STEP),
    "RGB_SAI": ("sat", SAT_STEP), "RM_SATU": ("sat", SAT_STEP),
    "RGB_SAD": ("sat", -SAT_STEP), "RM_SATD": ("sat", -SAT_STEP),
    "RGB_SPI": ("speed", SPD_STEP), "RM_SPDU": ("speed", SPD_STEP),
    "RGB_SPD": ("speed", -SPD_STEP), "RM_SPDD": ("speed", -SPD_STEP),
}
_TOGGLE = {"RGB_TOG", "RM_TOGG"}
_SOLID = {"RGB_SLD", "RGB_MODE_PLAIN", "RGB_M_P"}
_LAYER_COLOR = {"TOGGLE_LAYER_COLOR"}
TRACKED_KEYCODES = frozenset(_FORWARD | _REVERSE | set(_STEPS) | _TOGGLE | _SOLID | _LAYER_COLOR)


@dataclass(frozen=True)
class LightingState:
    """What the keyboard is believed to show. ``mode`` is the firmware's
    1-based effect number (what EEPROM stores), None until the user says."""
    mode: int | None = None
    hue: int = DEFAULT_HUE
    sat: int = DEFAULT_SAT
    speed: int = DEFAULT_SPEED
    on: bool = True
    layer_colors: bool = True

    def to_json(self) -> dict:
        return {"mode": self.mode, "hue": self.hue, "sat": self.sat, "speed": self.speed,
                "on": self.on, "layer_colors": self.layer_colors}

    @classmethod
    def from_json(cls, data: object) -> "LightingState":
        if not isinstance(data, dict):
            return cls()

        def byte(key: str, default: int) -> int:
            value = data.get(key)
            return value if isinstance(value, int) and 0 <= value <= 255 else default

        mode = data.get("mode")
        return cls(mode=mode if isinstance(mode, int) and mode >= 1 else None,
                   hue=byte("hue", DEFAULT_HUE), sat=byte("sat", DEFAULT_SAT),
                   speed=byte("speed", DEFAULT_SPEED),
                   on=data.get("on") is not False,
                   layer_colors=data.get("layer_colors") is not False)


def step_state(state: LightingState, code: str, shifted: bool, modes: int) -> LightingState:
    """``state`` after pressing a key with QMK/Oryx keycode ``code``; ``modes``
    is how many effects the firmware has (the RGB_MOD cycle length)."""
    forward = code in _FORWARD
    if forward or code in _REVERSE:
        if state.mode is None or modes < 1:
            return state
        if forward != shifted:
            mode = state.mode + 1 if state.mode + 1 <= modes else 1
        else:
            mode = state.mode - 1 if state.mode - 1 >= 1 else modes
        return replace(state, mode=mode)
    if code in _STEPS:
        field, delta = _STEPS[code]
        if shifted:
            delta = -delta
        value = getattr(state, field)
        if field == "hue":
            value = u8(value + delta)          # hue wraps around
        else:
            value = qadd8(value, delta) if delta > 0 else qsub8(value, -delta)
        return replace(state, **{field: value})
    if code in _TOGGLE:
        return replace(state, on=not state.on)
    if code in _SOLID:
        return replace(state, mode=1)
    if code in _LAYER_COLOR:
        return replace(state, layer_colors=not state.layer_colors)
    return state


def keys_with_lighting(codes: Iterable[tuple[int, int, str | None]]) -> list[tuple[int, int, str]]:
    """(layer, key index, code) of the keys that control the lights, from
    (layer, key index, tap code) triples."""
    return [(layer, index, code) for layer, index, code in codes
            if code is not None and code in LIGHTING_KEYCODES]


# Keycodes that change the lights (Oryx/QMK names) and what they do.
LIGHTING_KEYCODES: dict[str, str] = {
    "RGB_TOG": _("Turns the lights on or off"),
    "RM_TOGG": _("Turns the lights on or off"),
    "RGB_MOD": _("Next animation"),
    "RGB_MODE_FORWARD": _("Next animation"),
    "RM_NEXT": _("Next animation"),
    "RGB_RMOD": _("Previous animation"),
    "RGB_MODE_REVERSE": _("Previous animation"),
    "RM_PREV": _("Previous animation"),
    "RGB_HUI": _("Shifts the colour forward"),
    "RM_HUEU": _("Shifts the colour forward"),
    "RGB_HUD": _("Shifts the colour back"),
    "RM_HUED": _("Shifts the colour back"),
    "RGB_SAI": _("More saturation"),
    "RM_SATU": _("More saturation"),
    "RGB_SAD": _("Less saturation"),
    "RM_SATD": _("Less saturation"),
    "RGB_VAI": _("Brighter"),
    "RM_VALU": _("Brighter"),
    "RGB_VAD": _("Dimmer"),
    "RM_VALD": _("Dimmer"),
    "RGB_SPI": _("Faster animation"),
    "RM_SPDU": _("Faster animation"),
    "RGB_SPD": _("Slower animation"),
    "RM_SPDD": _("Slower animation"),
    "RGB_SLD": _("Solid colour"),
    "TOGGLE_LAYER_COLOR": _("Turns the layer colours on or off"),
    "LED_LEVEL": _("Status LED brightness"),
}


__all__ = ["EFFECTS", "EFFECTS_BY_NAME", "DESCRIPTIONS", "Effect", "EffectKind", "EffectState",
           "EffectRenderer", "FRAME_MS", "LED_LAYOUTS", "LIGHTING_KEYCODES", "LedLayout",
           "effect_states", "hsv_to_rgb", "LightingState", "step_state", "TRACKED_KEYCODES", "keys_with_lighting", "led_layout_for", "sin8",
           "atan2_8", "scale8", "scale16by8"]
