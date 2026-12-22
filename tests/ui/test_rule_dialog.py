"""RuleDialog: the per-rule on-screen key switches."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk  # noqa: E402

from vibemapp.models import AppRule, Layer, Layout, RuleMatch  # noqa: E402

HAVE_DISPLAY = Gdk.Display.get_default() is not None
if HAVE_DISPLAY:
    Adw.init()


@unittest.skipUnless(HAVE_DISPLAY, "needs a display")
class OnScreenKeysTests(unittest.TestCase):
    def test_switches_load_and_save(self) -> None:
        from vibemapp.ui.rule_dialog import RuleDialog
        layout = Layout("x", "X", (), (Layer(0, "Base", None, ()), Layer(1, "Game", None, ())))
        rule = AppRule("", "All Steam Games", 1, match=RuleMatch.STEAM_GAME,
                       show_held_modifiers=False, show_pointer=False)
        dialog = RuleDialog(layout=layout, running=[], existing=[rule],
                            on_done=lambda _r: None, rule=rule)
        self.assertTrue(dialog.hold_actions_row.get_active())
        self.assertFalse(dialog.held_modifiers_row.get_active())
        self.assertFalse(dialog.pointer_row.get_active())
        dialog.hold_actions_row.set_active(False)
        dialog.held_modifiers_row.set_active(True)
        dialog.pointer_row.set_active(True)
        built = dialog.build_rule()
        self.assertEqual((built.show_hold_actions, built.show_held_modifiers, built.show_pointer),
                         (False, True, True))
        self.assertEqual((built.match, built.layer_index), (RuleMatch.STEAM_GAME, 1))

    def test_hidden_without_layer_shell_and_values_kept(self) -> None:
        from vibemapp.ui import overlay_page
        from vibemapp.ui.rule_dialog import RuleDialog
        layout = Layout("x", "X", (), (Layer(0, "Base", None, ()), Layer(1, "Game", None, ())))
        rule = AppRule("", "All Steam Games", 1, match=RuleMatch.STEAM_GAME,
                       show_held_modifiers=False, show_pointer=True)
        original = overlay_page.layer_shell_available
        try:
            for available in (True, False):
                overlay_page.layer_shell_available = lambda a=available: a
                dialog = RuleDialog(layout=layout, running=[], existing=[rule],
                                    on_done=lambda _r: None, rule=rule)
                self.assertEqual(dialog.onscreen_group.get_visible(), available)
                built = dialog.build_rule()
                self.assertEqual((built.show_hold_actions, built.show_held_modifiers,
                                  built.show_pointer), (True, False, True))
        finally:
            overlay_page.layer_shell_available = original


@unittest.skipUnless(HAVE_DISPLAY, "needs a display")
class DesktopRuleTests(unittest.TestCase):
    LAYOUT = Layout("x", "X", (), (Layer(0, "Base", None, ()), Layer(1, "Game", None, ())))

    def dialog(self, rule: AppRule | None = None, desktop: bool = True):
        from vibemapp.ui.rule_dialog import DesktopState, RuleDialog
        state = DesktopState("2", ("1", "2"), "Danish", ("English (US)", "Danish"))
        return RuleDialog(layout=self.LAYOUT, running=[], existing=[], on_done=lambda _r: None,
                          rule=rule, desktop=state if desktop else None)

    def test_kinds_only_where_supported(self) -> None:
        self.assertTrue(self.dialog().desktop_kinds_group.get_visible())
        self.assertFalse(self.dialog(desktop=False).desktop_kinds_group.get_visible())

    def test_new_workspace_rule(self) -> None:
        dialog = self.dialog()
        dialog.on_kind_activated(dialog.kind_workspace_row)
        self.assertEqual(dialog.workspace_row.get_text(), "2")       # the active one
        self.assertFalse(dialog.title_group.get_visible())
        self.assertFalse(dialog.app_group.get_visible())
        dialog.workspace_row.set_text(" special:magic ")
        built = dialog.build_rule()
        self.assertEqual((built.match, built.app_class, built.title_pattern),
                         (RuleMatch.WORKSPACE, "special:magic", None))
        self.assertTrue(dialog.save_button.get_sensitive())
        dialog.workspace_row.set_text("  ")
        self.assertFalse(dialog.save_button.get_sensitive())

    def test_new_keyboard_layout_rule(self) -> None:
        dialog = self.dialog()
        dialog.on_kind_activated(dialog.kind_keyboard_layout_row)
        self.assertEqual(dialog.build_rule().app_class, "Danish")     # the selected one
        dialog.keyboard_layout_row.set_selected(0)
        built = dialog.build_rule()
        self.assertEqual((built.match, built.app_class), (RuleMatch.KEYBOARD_LAYOUT,
                                                          "English (US)"))

    def test_edit_keeps_a_layout_that_is_no_longer_configured(self) -> None:
        rule = AppRule("German", "German", 1, match=RuleMatch.KEYBOARD_LAYOUT, enabled=False)
        for desktop in (True, False):
            built = self.dialog(rule, desktop).build_rule()
            self.assertEqual((built.app_class, built.match, built.layer_index, built.enabled),
                             ("German", RuleMatch.KEYBOARD_LAYOUT, 1, False))


@unittest.skipUnless(HAVE_DISPLAY, "needs a display")
class PrefilledAppTests(unittest.TestCase):
    def test_opens_on_details_for_the_app(self) -> None:
        from gi.repository import Gio
        from vibemapp.ui.apps import AppEntry
        from vibemapp.ui.rule_dialog import RuleDialog
        layout = Layout("x", "X", (), (Layer(0, "Base", None, ()), Layer(1, "Code", None, ())))
        entry = AppEntry("kitty", "Kitty", Gio.ThemedIcon.new("kitty"))
        dialog = RuleDialog(layout=layout, running=[], existing=[],
                            on_done=lambda _r: None, app=entry)
        self.assertIs(dialog.nav.get_visible_page(), dialog.details_page)
        self.assertIs(dialog.nav.get_previous_page(dialog.details_page), dialog.kind_page)
        self.assertFalse(dialog.remove_group.get_visible())
        built = dialog.build_rule()
        self.assertEqual((built.match, built.app_class, built.display_name, built.layer_index),
                         (RuleMatch.APP, "kitty", "Kitty", 1))


if __name__ == "__main__":
    unittest.main()
