from __future__ import annotations

import json
import os
import tempfile
import unittest

from vibemapp.backend import geometries
from vibemapp.models import KeyBinding, KeyboardModel, Layer, Layout
from vibemapp.service import KeyboardService
from vibemapp.ui.lighting_tracker import LightingTracker


def layout(layout_id: str = "abc", disabled: tuple[str, ...] = ()) -> Layout:
    base = (KeyBinding(0, "Esc", tap_code="KC_ESCAPE"),
            KeyBinding(1, "Shift", tap_code="KC_LSHIFT", modifier="Shift"),
            KeyBinding(2, "Hue+", tap_code="RGB_HUI"),
            KeyBinding(3, "RGB→", tap_code="RGB_MOD"),
            KeyBinding(4, "Mod/Fn", tap_code="RGB_MOD", hold_label="L1"),
            KeyBinding(6, "Sat+", tap_code="RGB_SAI"))
    media = (KeyBinding(2, "", transparent=True),
             KeyBinding(3, "Tog", tap_code="RGB_TOG"))
    return Layout(layout_id, "Test", geometries.geometry_for(KeyboardModel.VOYAGER),
                  (Layer(0, "Base", keys=base), Layer(1, "Media", keys=media)),
                  disabled_animations=disabled)


class FakeService(KeyboardService):
    def __init__(self) -> None:
        super().__init__()
        self.layout: Layout | None = layout()
        self.layer = 0
        self.pressed: set[int] = set()

    def get_layout(self) -> Layout | None:
        return self.layout

    def get_active_layer(self) -> int:
        return self.layer

    def get_pressed_keys(self) -> set[int]:
        return set(self.pressed)

    def press(self, index: int) -> None:
        self.pressed.add(index)
        self.emit("key-event", index, True)

    def release(self, index: int) -> None:
        self.pressed.discard(index)
        self.emit("key-event", index, False)

    def tap(self, index: int) -> None:
        self.press(index)
        self.release(index)


class TrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 0.0
        self.service = FakeService()
        self.tracker = LightingTracker(self.service, path="", clock=lambda: self.now)
        self.changes = 0
        self.tracker.connect("changed", lambda *_a: self._count())

    def _count(self) -> None:
        self.changes += 1

    def tearDown(self) -> None:
        self.tracker.shutdown()

    def test_counts_nothing_until_calibrated(self) -> None:
        self.service.tap(3)
        self.assertIsNone(self.tracker.state.mode)
        self.assertIsNone(self.tracker.effect_name())
        self.service.tap(2)                         # hue still counts
        self.assertEqual(self.tracker.state.hue, 8)

    def test_mode_cycles_and_wraps(self) -> None:
        self.tracker.calibrate(mode=49)
        self.assertEqual(self.tracker.effect_name(), "RIVERFLOW")
        self.service.tap(3)
        self.assertEqual(self.tracker.effect_name(), "ORYX_WEBHID")
        self.service.tap(3)
        self.assertEqual(self.tracker.state.mode, 1)
        self.assertEqual(self.tracker.effect_name(), "SOLID_COLOR")

    def test_disabled_effects_shorten_the_cycle(self) -> None:
        self.service.layout = layout(disabled=("alphaMods",))
        self.service.emit("layout-loaded", self.service.layout)
        self.assertEqual(self.tracker.modes(), 49)
        self.tracker.calibrate(mode=2)
        self.assertEqual(self.tracker.effect_name(), "GRADIENT_UP_DOWN")

    def test_shift_reverses(self) -> None:
        self.tracker.calibrate(mode=1, hue=0)
        self.service.press(1)
        self.service.tap(3)
        self.service.tap(2)
        self.service.release(1)
        self.assertEqual(self.tracker.state.mode, 50)
        self.assertEqual(self.tracker.state.hue, 248)

    def test_hold_tap_counts_only_a_tap(self) -> None:
        self.tracker.calibrate(mode=5)
        self.service.press(4)
        self.assertEqual(self.tracker.state.mode, 5)   # not yet: might be a hold
        self.now = 0.1
        self.service.release(4)
        self.assertEqual(self.tracker.state.mode, 6)
        self.service.press(4)
        self.now = 2.0
        self.service.release(4)
        self.assertEqual(self.tracker.state.mode, 6)   # held: the layer, not RGB_MOD

    def test_other_layer_and_fall_through(self) -> None:
        self.tracker.calibrate(mode=5, hue=0)
        self.service.layer = 1
        self.service.tap(3)                            # RGB_TOG on Media
        self.assertFalse(self.tracker.state.on)
        self.assertEqual(self.tracker.state.mode, 5)
        self.service.tap(2)                            # transparent: Hue+ from Base
        self.assertEqual(self.tracker.state.hue, 8)

    def test_layer_change_after_press_counts_on_release(self) -> None:
        self.tracker.calibrate(mode=5)
        self.service.press(3)                          # Base: RGB_MOD, counted
        self.service.layer = 1
        self.service.release(3)
        self.assertEqual(self.tracker.state.mode, 6)
        self.assertTrue(self.tracker.state.on)
        self.service.press(0)                          # Esc: nothing at press
        self.service.layer = 0
        self.service.release(0)
        self.assertEqual(self.tracker.state.mode, 6)

    def test_following_emits_changed(self) -> None:
        before = self.changes
        self.tracker.following = True
        self.tracker.following = True
        self.assertEqual(self.changes, before + 1)

    def test_no_layout_ignores_presses(self) -> None:
        self.service.layout = None
        self.service.emit("layout-loaded", self.service.layout)
        self.tracker.calibrate(mode=3)
        self.service.tap(2)
        self.assertEqual(self.tracker.state, type(self.tracker.state)())


class PersistenceTests(unittest.TestCase):
    def test_state_is_saved_per_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "lighting.json")
            service = FakeService()
            tracker = LightingTracker(service, path=path)
            tracker.following = True
            tracker.calibrate(mode=12, hue=40)
            service.tap(2)
            tracker.shutdown()
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.assertTrue(data["following"])
            self.assertEqual(data["keyboards"]["abc"]["mode"], 12)

            again = LightingTracker(service, path=path)
            self.assertTrue(again.following)
            self.assertEqual(again.state.hue, 48)
            service.layout = layout("other")
            service.emit("layout-loaded", service.layout)
            self.assertFalse(again.calibrated)
            again.shutdown()

    def test_broken_file_starts_over(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "lighting.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{nope")
            with self.assertLogs("vibemapp.ui.lighting_tracker", "WARNING"):
                tracker = LightingTracker(FakeService(), path=path)
            self.assertFalse(tracker.following)
            tracker.shutdown()


if __name__ == "__main__":
    unittest.main()
