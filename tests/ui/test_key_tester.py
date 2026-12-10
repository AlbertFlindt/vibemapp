"""Key tester: logic, the Layout page's tester mode and its window action."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from vibemapp.ui.key_tester import CHATTER_MS, KeyState, KeyTester  # noqa: E402


class KeyTesterTests(unittest.TestCase):
    def test_pressed_untested_and_chatter(self) -> None:
        t = KeyTester([0, 1, 2])
        self.assertEqual(t.untested, {0, 1, 2})
        self.assertTrue(t.key_event(0, True, 1000))
        self.assertFalse(t.key_event(0, False, 1080))     # releases don't count
        self.assertTrue(t.key_event(0, True, 1300))      # a fast but human double tap
        self.assertEqual(t.state(0), KeyState.OK)
        t.key_event(1, True, 2000)
        t.key_event(1, False, 2004)
        t.key_event(1, True, 2012)                       # bounced
        self.assertEqual(t.state(1), KeyState.CHATTER)
        self.assertEqual(t.chatter[1], 12)
        self.assertEqual(t.state(2), KeyState.UNTESTED)
        self.assertEqual((t.tested, t.untested), (2, frozenset({2})))
        self.assertEqual(t.presses, {0: 2, 1: 2})

    def test_threshold_and_unknown_keys(self) -> None:
        t = KeyTester([0])
        t.key_event(0, True, 0)
        t.key_event(0, True, CHATTER_MS)                 # exactly the threshold is fine
        self.assertEqual(t.state(0), KeyState.OK)
        self.assertFalse(t.key_event(7, True, 10))       # not on this keyboard

    def test_reset(self) -> None:
        t = KeyTester([0, 1])
        t.key_event(0, True, 0)
        t.key_event(0, True, 1)
        t.reset([4])
        self.assertEqual((t.keys, t.presses, t.chatter), (frozenset({4}), {}, {}))


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class LayoutPageTesterTests(unittest.TestCase):
    def setUp(self) -> None:
        from vibemapp.ui.layout_page import LayoutPage
        from .test_layout_page import FakeController, FakeService
        Adw.init()
        self.service = FakeService()
        self.controller = FakeController()
        self.page = LayoutPage()
        self.page.setup(self.service, self.controller)
        self.addCleanup(self.page.teardown)

    def test_tester_mode(self) -> None:
        page = self.page
        page.set_tester_active(True)
        self.assertTrue(page.tester_active)
        self.assertEqual(page.footer_stack.get_visible_child_name(), "tester")
        self.assertIn("Press every key", page.tester_label.get_label())
        self.service.emit("key-event", 0, True)
        page.tester_key_event(1, True, 0)
        page.tester_key_event(1, True, 5)
        self.assertEqual(page.tester.state(0), KeyState.OK)
        self.assertEqual(page.keyboard_view._test[1], "chatter")
        self.assertIn("1 key chatters", page.tester_label.get_label())
        self.assertIn("2 of 4", page.tester_label.get_label())
        geo = page.keyboard_view._geometry[1]
        self.assertIn("5 ms", page.keyboard_view.tooltip_text_for(geo))
        geo = page.keyboard_view._geometry[3]
        self.assertEqual(page.keyboard_view.tooltip_text_for(geo), "Not pressed yet")
        page.on_tester_reset_clicked(None)
        self.assertEqual(page.tester.tested, 0)
        for i in range(4):
            page.tester_key_event(i, True, 100)
        self.assertEqual(page.tester_label.get_label(), "All 4 keys work")
        page.set_tester_active(False)
        self.assertIsNone(page.keyboard_view._test)
        self.assertEqual(page.footer_stack.get_visible_child_name(), "layer")

    def test_stops_when_the_layout_goes(self) -> None:
        self.page.set_tester_active(True)
        self.controller.state = "empty"
        self.assertFalse(self.page.tester_active)


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class WindowActionTests(unittest.TestCase):
    def test_actions_follow_the_layout(self) -> None:
        from gi.repository import GLib
        from vibemapp.mock_service import MockKeyboardService
        from vibemapp.ui.controller import DeviceController
        from vibemapp.ui.settings import MemorySettings
        from vibemapp.ui.window import Window
        from .test_mock_service import spin
        Adw.init()
        app = Adw.Application(application_id="io.github.albertflindt.Vibemapp.TesterTest")
        app.register(None)
        svc = MockKeyboardService(speed=50, autostart=False)
        self.addCleanup(svc.shutdown)
        settings = MemorySettings()
        controller = DeviceController(svc, settings)
        win = Window(app, svc, controller, settings)
        self.addCleanup(win.destroy)
        self.addCleanup(win.teardown)
        tester = win.lookup_action("key-tester")
        self.assertFalse(tester.get_enabled())
        self.assertFalse(win.lookup_action("export-layout").get_enabled())
        svc.simulate_plug()
        self.assertTrue(spin(lambda: controller.state == "ready"))
        self.assertTrue(win.lookup_action("export-layout").get_enabled())
        win.show_page("smart-layers")
        tester.change_state(GLib.Variant("b", True))
        self.assertEqual(win.content_stack.get_visible_child_name(), "layout")
        self.assertTrue(win.layout_page.tester_active)
        self.assertTrue(tester.get_state().get_boolean())
        svc.simulate_unplug()
        self.assertFalse(win.layout_page.tester_active)
        self.assertFalse(tester.get_state().get_boolean())
        self.assertFalse(tester.get_enabled())


if __name__ == "__main__":
    unittest.main()
