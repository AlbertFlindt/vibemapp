from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from vibemapp.backend import lighting  # noqa: E402
from vibemapp.backend import lighting_finder as finder  # noqa: E402
from vibemapp.models import KeyboardModel  # noqa: E402
from vibemapp.ui.find_animation_dialog import FindAnimationDialog  # noqa: E402

from .test_lighting_page import FakeController, FakeService, layout, rows  # noqa: E402


def children(widget: Gtk.Widget) -> list[Gtk.Widget]:
    out, child = [], widget.get_first_child()
    while child is not None:
        out.append(child)
        child = child.get_next_sibling()
    return out


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class FindAnimationDialogTests(unittest.TestCase):
    def setUp(self) -> None:
        Adw.init()
        self.layout = layout(("alphaMods",))
        states, _unknown = lighting.effect_states(self.layout.disabled_animations)
        self.dialog = FindAnimationDialog(
            self.layout, lighting.LED_LAYOUTS[KeyboardModel.VOYAGER], states)
        self.chosen: list[str] = []
        self.dialog.connect("chosen", lambda _d, name: self.chosen.append(name))

    def tearDown(self) -> None:
        self.dialog._stop()

    def test_turned_off_effects_are_left_out(self) -> None:
        self.assertEqual(len(self.dialog.candidates), 49)
        self.assertNotIn("ALPHAS_MODS", self.dialog.candidates)
        self.assertIn("49 animations match", self.dialog.count_label.get_label())
        self.assertFalse(self.dialog.results_group.get_visible())

    def test_answers_narrow_to_previews(self) -> None:
        self.assertEqual(self.dialog.question.key, "rest")
        answers = rows(self.dialog.question_list)
        self.assertEqual([r.get_title() for r in answers][-1], "Not Sure")
        self.dialog.answer(finder.STILL)
        self.assertEqual(self.dialog.question.key, "reacts")
        self.dialog.answer(False)
        self.assertEqual(self.dialog.question.key, "colours")
        self.assertTrue(self.dialog.results_group.get_visible())
        self.assertEqual(len(children(self.dialog.results_box)), 3)
        self.dialog.answer(finder.SEVERAL)
        self.assertIsNone(self.dialog.question)
        self.assertEqual(self.dialog.candidates, ["GRADIENT_UP_DOWN", "GRADIENT_LEFT_RIGHT"])
        self.dialog.choose("GRADIENT_LEFT_RIGHT")
        self.assertEqual(self.chosen, ["GRADIENT_LEFT_RIGHT"])

    def test_not_sure_skips_and_lists_many(self) -> None:
        while self.dialog.question is not None:
            self.dialog.answer(None)
        self.assertEqual(len(self.dialog.candidates), 49)
        self.assertTrue(self.dialog.results_list.get_visible())
        self.assertEqual(len(rows(self.dialog.results_list)), 49)
        self.dialog.restart()
        self.assertEqual(self.dialog.question.key, "rest")


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class FindFromPageTests(unittest.TestCase):
    def test_choosing_calibrates_and_follows(self) -> None:
        Adw.init()
        from vibemapp.ui.lighting_page import LightingPage
        page = LightingPage()
        page.setup(FakeService(), FakeController())
        try:
            dialog = page.find_animation()
            self.assertIsNotNone(dialog)
            dialog.choose("BREATHING")
            self.assertTrue(page.follow_row.get_active())
            self.assertEqual(page._tracker.state.mode, 4)
            self.assertEqual(page.effect_title.get_label(), "Breathing")
        finally:
            page.teardown()


if __name__ == "__main__":
    unittest.main()
