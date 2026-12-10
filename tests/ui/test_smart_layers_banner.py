"""Smart Layers banner per desktop, and the GNOME extension state helper."""

from __future__ import annotations

import os
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GObject, Gtk  # noqa: E402

from vibemapp import desktop  # noqa: E402
from vibemapp.mock_service import MockKeyboardService  # noqa: E402
from vibemapp.ui import gnome_extension as gx  # noqa: E402
from vibemapp.ui.controller import DeviceController  # noqa: E402
from vibemapp.ui.settings import MemorySettings  # noqa: E402
from vibemapp.ui.smart_layers_page import SmartLayersPage, banner_text  # noqa: E402


class StateTests(unittest.TestCase):
    def test_state_from_info(self) -> None:
        self.assertEqual(gx.state_from_info({}), gx.MISSING)
        self.assertEqual(gx.state_from_info({"enabled": True, "state": 1.0}), gx.ENABLED)
        self.assertEqual(gx.state_from_info({"enabled": False, "state": 2.0}), gx.DISABLED)
        self.assertEqual(gx.state_from_info({"enabled": True, "state": 3.0}), gx.FAILED)
        self.assertEqual(gx.state_from_info({"enabled": True, "state": 4.0}), gx.FAILED)

    def test_banner_text(self) -> None:
        title, button = banner_text(desktop.GNOME, gx.DISABLED)
        self.assertIn("extension", title)
        self.assertEqual(button, "_Enable")
        self.assertIn("Log out", banner_text(desktop.GNOME, gx.MISSING)[0])
        self.assertIsNone(banner_text(desktop.GNOME, gx.FAILED)[1])
        self.assertIn("KWin", banner_text(desktop.PLASMA)[0])
        self.assertIn("wlroots", banner_text(desktop.OTHER)[0])
        self.assertIn("niri", banner_text(desktop.NIRI)[0])
        self.assertIn("python-pywayland", banner_text(desktop.OTHER, pywayland=False)[0])


class FakeExtension(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, state: str) -> None:
        super().__init__()
        self._state = state
        self.enables = 0
        self.closed = False

    def state(self) -> str:
        return self._state

    def enable(self) -> bool:
        self.enables += 1
        self._state = gx.ENABLED
        return True

    def close(self) -> None:
        self.closed = True


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class PageBannerTests(unittest.TestCase):
    def setUp(self) -> None:
        Adw.init()
        os.environ["VIBEMAPP_MOCK_NO_HYPRLAND"] = "1"
        self.addCleanup(os.environ.pop, "VIBEMAPP_MOCK_NO_HYPRLAND", None)
        self.service = MockKeyboardService(speed=50, autostart=False)
        self.addCleanup(self.service.shutdown)
        self.controller = DeviceController(self.service, MemorySettings())
        self.page = SmartLayersPage()
        self.addCleanup(self.page.teardown)

    def test_gnome_disabled_extension_offers_enable(self) -> None:
        ext = FakeExtension(gx.DISABLED)
        self.page.setup(self.service, self.controller, lambda _t: None,
                        desktop_name=desktop.GNOME, extension=ext)
        self.assertTrue(self.page.banner.get_revealed())
        self.assertEqual(self.page.banner.get_button_label(), "_Enable")
        self.page.banner.emit("button-clicked")
        self.assertEqual(ext.enables, 1)
        self.assertIn("responding", self.page.banner.get_title())   # enabled, no events yet
        self.service.simulate_focus_source(True)
        self.assertFalse(self.page.banner.get_revealed())
        self.page.teardown()
        self.assertTrue(ext.closed)

    def test_extension_change_updates_banner(self) -> None:
        ext = FakeExtension(gx.MISSING)
        self.page.setup(self.service, self.controller, lambda _t: None,
                        desktop_name=desktop.GNOME, extension=ext)
        self.assertIn("Log out", self.page.banner.get_title())
        ext._state = gx.DISABLED
        ext.emit("changed")
        self.assertEqual(self.page.banner.get_button_label(), "_Enable")

    def test_other_desktop_has_no_button(self) -> None:
        self.page.setup(self.service, self.controller, lambda _t: None,
                        desktop_name=desktop.OTHER)
        self.assertTrue(self.page.banner.get_revealed())
        self.assertIsNone(self.page.banner.get_button_label())



@unittest.skipUnless(Gtk.init_check(), "needs a display")
class SidebarTests(unittest.TestCase):
    app: Adw.Application

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = Adw.Application(application_id="io.github.albertflindt.Vibemapp.SidebarTest")
        cls.app.register(None)

    def window(self, **env: str):
        from vibemapp.ui.window import Window
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            svc = MockKeyboardService(autostart=False)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        settings = MemorySettings()
        win = Window(self.app, svc, DeviceController(svc, settings), settings)
        self.addCleanup(svc.shutdown)
        self.addCleanup(win.destroy)
        self.addCleanup(win.teardown)
        return svc, win

    def test_grayed_out_without_any_focus_source(self) -> None:
        svc, win = self.window(VIBEMAPP_MOCK_NO_FOCUS_SOURCE="1")
        self.assertFalse(svc.focus_source_supported())
        self.assertFalse(win.smart_layers_item.get_enabled())
        self.assertTrue(win.smart_layers_item.get_tooltip())
        win.show_page("smart-layers")
        self.assertEqual(win.content_stack.get_visible_child_name(), "layout")
        self.assertFalse(win.lookup_action("add-rule").get_enabled())

    def test_unreachable_source_keeps_the_page(self) -> None:
        svc, win = self.window(VIBEMAPP_MOCK_NO_HYPRLAND="1")
        self.assertTrue(svc.focus_source_supported())
        self.assertTrue(win.smart_layers_item.get_enabled())
        win.show_page("smart-layers")
        self.assertEqual(win.content_stack.get_visible_child_name(), "smart-layers")


if __name__ == "__main__":
    unittest.main()
