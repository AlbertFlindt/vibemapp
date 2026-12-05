from __future__ import annotations

import random
import unittest

from vibemapp.backend import geometries, lighting
from vibemapp.backend.lighting import EffectRenderer
from vibemapp.backend.oryx_api import parse_layout
from vibemapp.models import KeyboardModel

# zsa/qmk_firmware firmware25: rgb_matrix_effects.inc order, with the MULTI
# variants each header defines after its single one, minus STARLIGHT_SMOOTH
# (not in the boards' keyboard.json), then the zsa/oryx module's custom effect.
FIRMWARE_ORDER = (
    "SOLID_COLOR", "ALPHAS_MODS", "GRADIENT_UP_DOWN", "GRADIENT_LEFT_RIGHT", "BREATHING",
    "BAND_SAT", "BAND_VAL", "BAND_PINWHEEL_SAT", "BAND_PINWHEEL_VAL", "BAND_SPIRAL_SAT",
    "BAND_SPIRAL_VAL", "CYCLE_ALL", "CYCLE_LEFT_RIGHT", "CYCLE_UP_DOWN",
    "RAINBOW_MOVING_CHEVRON", "CYCLE_OUT_IN", "CYCLE_OUT_IN_DUAL", "CYCLE_PINWHEEL",
    "CYCLE_SPIRAL", "DUAL_BEACON", "RAINBOW_BEACON", "RAINBOW_PINWHEELS", "FLOWER_BLOOMING",
    "RAINDROPS", "JELLYBEAN_RAINDROPS", "HUE_BREATHING", "HUE_PENDULUM", "HUE_WAVE",
    "PIXEL_RAIN", "PIXEL_FLOW", "PIXEL_FRACTAL", "TYPING_HEATMAP", "DIGITAL_RAIN",
    "SOLID_REACTIVE_SIMPLE", "SOLID_REACTIVE", "SOLID_REACTIVE_WIDE",
    "SOLID_REACTIVE_MULTIWIDE", "SOLID_REACTIVE_CROSS", "SOLID_REACTIVE_MULTICROSS",
    "SOLID_REACTIVE_NEXUS", "SOLID_REACTIVE_MULTINEXUS", "SPLASH", "MULTISPLASH",
    "SOLID_SPLASH", "SOLID_MULTISPLASH", "STARLIGHT", "STARLIGHT_DUAL_SAT",
    "STARLIGHT_DUAL_HUE", "RIVERFLOW", "ORYX_WEBHID",
)

# A Voyager layout's disabledAnimations and the #undef ENABLE_RGB_MATRIX_*
# lines of the same revision's exported config.h (2026-12-05).
ORYX_DISABLED = (
    "alphaMods", "reactiveCross", "gradientUpDown", "pendulum", "reactiveMulticross",
    "reactiveSplash", "gradientLeftRight", "spinBandSat", "reactiveNexus", "starlightDualHue",
    "spinBandHue", "cyclePinwheel", "rainbowBeacon", "reactiveMultinexus",
    "reactiveSolidSplash", "reactiveSolidMultisplash")
CONFIG_H_UNDEFS = {
    "ALPHAS_MODS", "GRADIENT_UP_DOWN", "GRADIENT_LEFT_RIGHT", "BAND_PINWHEEL_SAT",
    "BAND_PINWHEEL_VAL", "CYCLE_PINWHEEL", "RAINBOW_BEACON", "HUE_PENDULUM",
    "SOLID_REACTIVE_CROSS", "SOLID_REACTIVE_MULTICROSS", "SOLID_REACTIVE_NEXUS",
    "SOLID_REACTIVE_MULTINEXUS", "SPLASH", "SOLID_SPLASH", "SOLID_MULTISPLASH",
    "STARLIGHT_DUAL_HUE"}

BOARDS = (KeyboardModel.VOYAGER, KeyboardModel.MOONLANDER)


class Lib8tionTests(unittest.TestCase):
    def test_sin8(self) -> None:
        self.assertEqual([lighting.sin8(x) for x in (0, 64, 128, 192)], [128, 255, 128, 1])
        self.assertEqual(lighting.cos8(0), 255)

    def test_atan2_8_quadrants(self) -> None:
        self.assertEqual(lighting.atan2_8(0, 5), 0)
        self.assertEqual(lighting.atan2_8(0, -5), 128)
        self.assertEqual(lighting.atan2_8(1, 1), 32)
        self.assertEqual(lighting.atan2_8(5, 0), 64)
        self.assertEqual(lighting.atan2_8(-5, 0), 192)

    def test_scale8_is_fixed(self) -> None:
        self.assertEqual(lighting.scale8(255, 255), 255)
        self.assertEqual(lighting.scale8(128, 0), 0)
        self.assertEqual(lighting.scale16by8(1000, 127), 500)

    def test_hsv_to_rgb(self) -> None:
        self.assertEqual(lighting.hsv_to_rgb(0, 255, 255), (255, 0, 0))
        self.assertEqual(lighting.hsv_to_rgb(85, 255, 255), (0, 255, 0))
        self.assertEqual(lighting.hsv_to_rgb(170, 255, 255), (0, 0, 255))
        self.assertEqual(lighting.hsv_to_rgb(42, 0, 200), (200, 200, 200))


class EffectListTests(unittest.TestCase):
    def test_firmware_order(self) -> None:
        self.assertEqual(tuple(e.name for e in lighting.EFFECTS), FIRMWARE_ORDER)
        self.assertFalse(lighting.EFFECTS[0].optional)
        self.assertFalse(lighting.EFFECTS[-1].optional)

    def test_oryx_names_are_unique(self) -> None:
        names = [n for e in lighting.EFFECTS for n in e.oryx]
        self.assertEqual(len(names), len(set(names)))

    def test_verified_names_match_config_h(self) -> None:
        off = {lighting._BY_ORYX[n].name for n in ORYX_DISABLED}
        self.assertEqual(off, CONFIG_H_UNDEFS)
        for name in ORYX_DISABLED:
            self.assertTrue(lighting._BY_ORYX[name].oryx_verified, name)

    def test_states_number_the_cycle(self) -> None:
        states, unknown = lighting.effect_states(ORYX_DISABLED + ("sparkles",))
        self.assertEqual(unknown, ("sparkles",))
        on = [s for s in states if s.enabled]
        self.assertEqual(len(on), len(FIRMWARE_ORDER) - len(CONFIG_H_UNDEFS))
        self.assertEqual([s.mode for s in on], list(range(1, len(on) + 1)))
        by_name = {s.effect.name: s for s in states}
        self.assertEqual(by_name["SOLID_COLOR"].mode, 1)
        self.assertEqual(by_name["BREATHING"].mode, 2)
        self.assertIsNone(by_name["SPLASH"].mode)

    def test_nothing_disabled(self) -> None:
        states, unknown = lighting.effect_states(())
        self.assertTrue(all(s.enabled for s in states))
        self.assertEqual(unknown, ())


class LedLayoutTests(unittest.TestCase):
    def test_every_key_has_one_led(self) -> None:
        for model in BOARDS:
            leds = lighting.LED_LAYOUTS[model]
            self.assertEqual(sorted(leds.key_of_led), list(range(geometries.KEY_COUNTS[model])))

    def test_moonlander_leds_run_by_column(self) -> None:
        leds = lighting.LED_LAYOUTS[KeyboardModel.MOONLANDER]
        # LED 1 is the second key of the leftmost column (Oryx index 7).
        self.assertEqual(leds.key_of_led[:2], (0, 7))
        self.assertEqual(leds.center, (120, 36))

    def test_unsupported_boards(self) -> None:
        self.assertIsNone(lighting.led_layout_for(KeyboardModel.ERGODOX_EZ))
        self.assertIsNone(lighting.led_layout_for(None))


class RendererTests(unittest.TestCase):
    def renderer(self, effect: str, model=KeyboardModel.VOYAGER) -> EffectRenderer:
        return EffectRenderer(lighting.LED_LAYOUTS[model], effect, random.Random(7))

    def test_every_effect_runs_on_both_boards(self) -> None:
        for model in BOARDS:
            for effect in lighting.EFFECTS:
                r = self.renderer(effect.name, model)
                for t in range(0, 2000, 33):
                    if t == 330:
                        r.press(10, t)
                    r.advance(t)
                    for color in r.colors:
                        self.assertTrue(all(0 <= c <= 255 for c in color), (effect.name, color))
                self.assertEqual(len(r.key_colors()), r.leds.count)

    def test_cycle_left_right_formula(self) -> None:
        r = self.renderer("CYCLE_LEFT_RIGHT")
        r.advance(1000)
        frame_t = 1000 // lighting.FRAME_MS * lighting.FRAME_MS
        time = lighting.scale16by8(frame_t, lighting.qadd8(127 // 4, 1)) & 0xFF
        x, _y = r.leds.points[5]
        self.assertEqual(r.colors[5], lighting.hsv_to_rgb(x - time, 255, 255))

    def test_reactive_lights_the_pressed_key(self) -> None:
        r = self.renderer("SOLID_REACTIVE_SIMPLE")
        r.advance(100)
        self.assertTrue(all(c == (0, 0, 0) for c in r.colors))
        r.press(10, 100)
        r.advance(130)
        led = r.leds.led_of_key(10)
        self.assertGreater(max(r.colors[led]), 200)
        self.assertEqual(r.colors[led - 1], (0, 0, 0))
        r.advance(5000)
        self.assertEqual(r.colors[led], (0, 0, 0))

    def test_splash_spreads(self) -> None:
        r = self.renderer("SOLID_SPLASH")
        r.press(10, 0)
        r.advance(200)
        lit = sum(1 for c in r.colors if max(c) > 0)
        self.assertGreater(lit, 1)

    def test_typing_heatmap_decays(self) -> None:
        r = self.renderer("TYPING_HEATMAP")
        r.advance(0)
        r.press(10, 0)
        r.advance(30)
        self.assertGreater(max(r.colors[r.leds.led_of_key(10)]), 0)
        r.advance(2000)
        self.assertTrue(all(c == (0, 0, 0) for c in r.colors))

    def test_splash_ring_has_not_reached_far_keys(self) -> None:
        # uint16_t effect = tick - dist: before the ring reaches an LED it wraps
        # past 255 and the LED stays dark (zsa/qmk_firmware firmware25).
        for effect in ("SPLASH", "MULTISPLASH", "SOLID_SPLASH", "SOLID_MULTISPLASH",
                       "SOLID_REACTIVE_NEXUS", "SOLID_REACTIVE_MULTINEXUS"):
            for model in BOARDS:
                r = self.renderer(effect, model)
                r.advance(0)
                r.press(10, 0)
                r.advance(lighting.FRAME_MS)
                lit = sum(1 for c in r.colors if max(c) > 0)
                self.assertLessEqual(lit, 3, (effect, model))

    def test_sqrt16_takes_16_bits(self) -> None:
        self.assertEqual(lighting.sqrt16(65025), 255)
        self.assertEqual(lighting.sqrt16(240 * 240 + 91 * 91), lighting.sqrt16(346))

    def test_typing_heatmap_stays_on_its_half(self) -> None:
        r = self.renderer("TYPING_HEATMAP")
        r.advance(0)
        led = 0                                         # Voyager top-left, x = 0
        r.press(r.leds.key_of_led[led], 0)
        heated = [i for i, h in enumerate(r._heat) if h]
        self.assertTrue(all(r.leds.points[i][0] <= 40 for i in heated),
                        [r.leds.points[i] for i in heated])

    def test_typing_heatmap_cools_one_step_per_frame(self) -> None:
        r = self.renderer("TYPING_HEATMAP")
        r.advance(0)
        led = r.leds.led_of_key(10)
        r.press(10, 0)
        self.assertEqual(r._heat[led], 32)
        r.advance(25 * lighting.FRAME_MS)               # 25 frames, 25 ms apart or more
        self.assertEqual(r._heat[led], 32 - 25)
        for _ in range(8):
            r.press(10, 25 * lighting.FRAME_MS)
        self.assertEqual(r._heat[led], 255)
        r.advance(60_000)                               # window hidden for a minute
        self.assertEqual(r._heat[led], 0)

    def test_pixel_flow_starts_full(self) -> None:
        r = self.renderer("PIXEL_FLOW")
        r.advance(0)
        self.assertGreater(sum(1 for c in r.colors if max(c) > 0), 5)

    def test_advance_only_reports_new_frames(self) -> None:
        r = self.renderer("CYCLE_ALL")
        self.assertTrue(r.advance(0))
        self.assertFalse(r.advance(lighting.FRAME_MS - 1))
        self.assertTrue(r.advance(lighting.FRAME_MS))


class StepStateTests(unittest.TestCase):
    def test_mode_wraps_and_shift_reverses(self) -> None:
        state = lighting.LightingState(mode=48)
        state = lighting.step_state(state, "RGB_MOD", False, 48)
        self.assertEqual(state.mode, 1)
        self.assertEqual(lighting.step_state(state, "RGB_MOD", True, 48).mode, 48)
        self.assertEqual(lighting.step_state(state, "RGB_RMOD", False, 48).mode, 48)
        self.assertEqual(lighting.step_state(state, "RGB_MODE_FORWARD", False, 48).mode, 2)

    def test_unknown_mode_stays_unknown(self) -> None:
        state = lighting.LightingState()
        self.assertIsNone(lighting.step_state(state, "RGB_MOD", False, 48).mode)
        self.assertEqual(lighting.step_state(state, "RGB_SLD", False, 48).mode, 1)

    def test_hue_wraps_sat_and_speed_saturate(self) -> None:
        state = lighting.LightingState(mode=1, hue=252, sat=250, speed=8)
        self.assertEqual(lighting.step_state(state, "RGB_HUI", False, 48).hue, 4)
        self.assertEqual(lighting.step_state(state, "RGB_HUI", True, 48).hue, 244)
        self.assertEqual(lighting.step_state(state, "RGB_SAI", False, 48).sat, 255)
        self.assertEqual(lighting.step_state(state, "RGB_SPD", False, 48).speed, 0)

    def test_toggles(self) -> None:
        state = lighting.LightingState(mode=3)
        self.assertFalse(lighting.step_state(state, "RGB_TOG", False, 48).on)
        self.assertFalse(lighting.step_state(state, "TOGGLE_LAYER_COLOR", False, 48).layer_colors)
        self.assertEqual(lighting.step_state(state, "KC_A", False, 48), state)

    def test_json_round_trip(self) -> None:
        state = lighting.LightingState(mode=7, hue=9, sat=10, speed=11, on=False)
        self.assertEqual(lighting.LightingState.from_json(state.to_json()), state)
        self.assertEqual(lighting.LightingState.from_json({"mode": 0, "hue": 999}),
                         lighting.LightingState())
        self.assertEqual(lighting.LightingState.from_json("junk"), lighting.LightingState())


class OryxConfigTests(unittest.TestCase):
    def test_parse_disabled_animations(self) -> None:
        data = {"hashId": "x", "title": "t", "geometry": "voyager",
                "revision": {"layers": [], "config": {"disabledAnimations": ["alphaMods", 3]}}}
        self.assertEqual(parse_layout(data).disabled_animations, ("alphaMods",))
        data["revision"]["config"] = {"danish": True}
        self.assertEqual(parse_layout(data).disabled_animations, ())


if __name__ == "__main__":
    unittest.main()
