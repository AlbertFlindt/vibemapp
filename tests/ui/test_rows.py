from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from vibemapp.ui.rows import plain_text  # noqa: E402


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class PlainTextTests(unittest.TestCase):
    def test_markup_characters_stay_text(self) -> None:
        Adw.init()
        row = plain_text(Adw.SwitchRow(), "Ctrl+<", "Hold < on Layer 2 · Sym & Num")
        self.assertFalse(row.get_use_markup())
        self.assertEqual(row.get_title(), "Ctrl+<")
        self.assertEqual(row.get_subtitle(), "Hold < on Layer 2 · Sym & Num")


if __name__ == "__main__":
    unittest.main()
