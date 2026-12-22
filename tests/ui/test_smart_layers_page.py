"""Smart Layers page: Hold Layer, and rules by workspace and keyboard layout."""

from __future__ import annotations

import os
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from vibemapp.mock_service import MockKeyboardService  # noqa: E402
from vibemapp.models import AppRule, RuleMatch  # noqa: E402
from vibemapp.ui.controller import DeviceController  # noqa: E402
from vibemapp.ui.settings import MemorySettings  # noqa: E402
from vibemapp.ui.smart_layers_page import SmartLayersPage  # noqa: E402

from .test_mock_service import spin  # noqa: E402

WORKSPACE = AppRule("3", "Workspace 3", 2, match=RuleMatch.WORKSPACE)


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class SmartLayersPageTests(unittest.TestCase):
    def make(self) -> None:
        Adw.init()
        self.service = MockKeyboardService(speed=50, autostart=False)
        self.addCleanup(self.service.shutdown)
        self.controller = DeviceController(self.service, MemorySettings())
        self.page = SmartLayersPage()
        self.addCleanup(self.page.teardown)
        self.page.setup(self.service, self.controller, lambda _t: None)
        self.service.simulate_plug()
        self.assertTrue(spin(lambda: self.controller.state == "ready", timeout=5))
        self.service.props.smart_layers_enabled = True

    def test_hold_row(self) -> None:
        self.make()
        self.page.hold_row.set_selected(3)                     # Off, layer 0, 1, 2
        self.assertEqual(self.service.get_layer_hold(), 2)
        self.assertIn("Held on Layer 2", self.page.status_target.get_label())
        self.service.hold_layer(1)                             # from the tray or a script
        self.assertEqual(self.page.hold_row.get_selected(), 2)
        self.page.hold_row.set_selected(0)
        self.assertIsNone(self.service.get_layer_hold())
        self.assertNotIn("Held", self.page.status_target.get_label())

    def test_workspace_rule_shows_when_active(self) -> None:
        self.make()
        self.service.set_rules([WORKSPACE])
        row = self.page._rows()[0]
        self.assertNotIn("Active now", row.get_subtitle())
        self.service.simulate_desktop_state("3")
        row = self.page._rows()[0]
        self.assertIn("Active now", row.get_subtitle())
        self.assertEqual(row.get_title(), "Workspace 3")

    def test_unsupported_desktop_says_so(self) -> None:
        os.environ["VIBEMAPP_MOCK_NO_DESKTOP_RULES"] = "1"
        self.addCleanup(os.environ.pop, "VIBEMAPP_MOCK_NO_DESKTOP_RULES", None)
        self.make()
        self.service.set_rules([WORKSPACE])
        self.assertIn("needs Hyprland", self.page._rows()[0].get_subtitle())


if __name__ == "__main__":
    unittest.main()
