from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GObject, Gtk  # noqa: E402

from vibemapp.backend import geometries  # noqa: E402
from vibemapp.models import Device, KeyBinding, KeyboardModel, Layer, Layout  # noqa: E402
from vibemapp.service import KeyboardService  # noqa: E402
from vibemapp.ui.lighting_page import LightingPage  # noqa: E402


def layout(disabled: tuple[str, ...] = ()) -> Layout:
    keys = (KeyBinding(0, "Esc", tap_code="KC_ESCAPE"),
            KeyBinding(3, "RGB→", tap_code="RGB_MOD"))
    return Layout("abc", "Test", geometries.geometry_for(KeyboardModel.VOYAGER),
                  (Layer(0, "Base", keys=keys), Layer(1, "Media",
                                                      keys=(KeyBinding(5, "Bri+",
                                                                       tap_code="RGB_VAI",
                                                                       color="#2190a4"),))),
                  disabled_animations=disabled)


class FakeService(KeyboardService):
    def __init__(self, model: KeyboardModel = KeyboardModel.VOYAGER) -> None:
        super().__init__()
        self.layout: Layout | None = layout(("alphaMods", "reactiveSplash", "sparkles"))
        self.device = Device("d", model, model.value, "/dev/null")

    def get_layout(self) -> Layout | None:
        return self.layout

    def get_connected_device(self) -> Device | None:
        return self.device


class FakeController(GObject.Object):
    state = GObject.Property(type=str, default="ready")


def rows(box: Gtk.ListBox) -> list[Adw.ActionRow]:
    out = []
    child = box.get_first_child()
    while child is not None:
        out.append(child)
        child = child.get_next_sibling()
    return out


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class LightingPageTests(unittest.TestCase):
    def setUp(self) -> None:
        Adw.init()
        self.service = FakeService()
        self.page = LightingPage()
        self.page.setup(self.service, FakeController())

    def tearDown(self) -> None:
        self.page.teardown()

    def test_lists_effects_in_cycle_order(self) -> None:
        self.assertEqual(self.page.stack.get_visible_child_name(), "lighting")
        effects = rows(self.page.effects_list)
        # 50 effects plus the row naming the unknown Oryx name.
        self.assertEqual(len(effects), 51)
        self.assertEqual(effects[0].get_title(), "Solid Colour")
        self.assertEqual(effects[1].get_subtitle(), "Turned off in Oryx")
        self.assertIn("sparkles", effects[-1].get_subtitle())
        self.assertIn("48 of 50", self.page.effects_group.get_description())

    def test_select_effect(self) -> None:
        self.page.select_effect("BREATHING")
        self.assertEqual(self.page.effect_title.get_label(), "Breathing")
        self.assertIn("4 of 48", self.page.effect_caption.get_label())
        self.page.select_effect("SPLASH")
        self.assertIn("Turned off in Oryx", self.page.effect_caption.get_label())

    def test_lighting_keys(self) -> None:
        keys = rows(self.page.keys_list)
        self.assertEqual([r.get_title() for r in keys], ["RGB→", "Bri+"])
        self.assertIn("Media", keys[1].get_subtitle())

    def test_layer_colours(self) -> None:
        layers = rows(self.page.layers_list)
        self.assertTrue(self.page.layers_group.get_visible())
        self.assertEqual(len(layers), 1)
        self.assertIn("1 coloured key", layers[0].get_subtitle())
        self.page.show_layer_colors(1)
        colors = self.page.keyboard_view._led
        self.assertEqual(colors[5], (0x21, 0x90, 0xa4))
        self.assertEqual(colors[0], (0, 0, 0))
        self.assertIn("Media", self.page.effect_title.get_label())
        self.page.select_effect("BREATHING")
        self.assertIsNone(self.page._shown_layer)
        self.assertEqual(self.page.effect_title.get_label(), "Breathing")

    def test_unsupported_board(self) -> None:
        self.service.device = Device("d", KeyboardModel.PLANCK_EZ, "Planck", "/dev/null")
        self.page.refresh()
        self.assertEqual(self.page.stack.get_visible_child_name(), "unsupported")

    def test_no_layout(self) -> None:
        self.service.layout = None
        self.page.refresh()
        self.assertEqual(self.page.stack.get_visible_child_name(), "no-keyboard")

    def test_key_presses_reach_the_renderer(self) -> None:
        renderer = self.page._renderer
        self.assertIsNotNone(renderer)
        self.page._on_view_pressed(None, 1, -100, -100)        # outside any key
        self.assertEqual(len(renderer._hits), 0)
        self.page.select_effect("SOLID_REACTIVE_SIMPLE")
        geo = self.page.keyboard_view._geometry[3]
        renderer.press(geo.index, 0)
        self.assertEqual(len(renderer._hits), 1)


if __name__ == "__main__":
    unittest.main()
