"""wlroots focus source: toplevel state and the factory. The Wayland connection
is covered by the manual ``tests/backend/wayland_nested.py``."""

from __future__ import annotations

import struct
import tempfile
import unittest

from vibemapp.backend.focus import NullFocusWatcher, WlrFocusWatcher, create_focus_watcher
from vibemapp.backend.focus.wlr import (STATE_ACTIVATED, WlrToplevels, parse_state,
                                        pywayland_available, wlr_toplevel_supported)


def states(*values: int) -> set[int]:
    return parse_state(struct.pack(f"={len(values)}I", *values))


class ParseTests(unittest.TestCase):
    def test_state(self) -> None:
        self.assertEqual(parse_state(b""), set())
        self.assertEqual(states(0, STATE_ACTIVATED), {0, STATE_ACTIVATED})
        self.assertEqual(parse_state(struct.pack("=I", 3) + b"\x01"), {3})   # trailing junk


class ToplevelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.t = WlrToplevels()

    def add(self, key: str, app_id: str, title: str = "", active: bool = False,
            output: str | None = None) -> None:
        self.t.new(key)
        self.t.app_id(key, app_id)
        self.t.title(key, title)
        self.t.state(key, states(STATE_ACTIVATED) if active else set())
        if output:
            self.t.output_enter(key, output)
        self.t.done(key)

    def test_double_buffered(self) -> None:
        self.add("a", "kitty", "nvim", active=True, output="DP-1")
        self.t.title("a", "htop")
        self.assertEqual(self.t.focus(), ("kitty", "nvim"))      # not until done
        self.t.done("a")
        self.assertEqual(self.t.focus(), ("kitty", "htop"))
        self.assertEqual(self.t.focused_output(), "DP-1")

    def test_focus_moves(self) -> None:
        self.add("a", "kitty", active=True)
        self.add("b", "firefox")
        self.assertEqual(self.t.focus()[0], "kitty")
        # The compositor deactivates a and activates b; either order works.
        self.t.state("b", states(STATE_ACTIVATED))
        self.t.done("b")
        self.assertEqual(self.t.focus()[0], "firefox")
        self.t.state("a", set())
        self.t.done("a")
        self.assertEqual(self.t.focus()[0], "firefox")
        self.assertEqual([a.app_class for a in self.t.running_apps()], ["firefox", "kitty"])
        self.t.state("b", set())
        self.t.done("b")
        self.assertEqual(self.t.focus(), ("", ""))

    def test_closed_and_outputs(self) -> None:
        self.add("a", "kitty", active=True, output="DP-1")
        self.t.output_enter("a", "HDMI-A-1")
        self.t.output_leave("a", "DP-1")
        self.t.done("a")
        self.assertEqual(self.t.focused_output(), "HDMI-A-1")
        self.t.forget_output("HDMI-A-1")
        self.assertIsNone(self.t.focused_output())
        self.add("b", "kitty", "second")
        self.add("c", "")                       # no app ID yet: not listed
        self.assertEqual([(a.app_class, a.title) for a in self.t.running_apps()],
                         [("kitty", "")])
        self.t.closed("a")
        self.assertEqual(self.t.focus(), ("", ""))
        self.assertEqual([(a.app_class, a.title) for a in self.t.running_apps()],
                         [("kitty", "second")])
        self.t.closed("unknown")
        self.t.title("unknown", "x")
        self.t.done("unknown")


class FactoryTests(unittest.TestCase):
    def test_no_display(self) -> None:
        self.assertFalse(wlr_toplevel_supported("vibemapp-no-such-display"))
        with tempfile.TemporaryDirectory() as runtime:
            self.assertIsInstance(create_focus_watcher(runtime, environ={
                "XDG_CURRENT_DESKTOP": "sway", "WAYLAND_DISPLAY": "vibemapp-no-such-display"}),
                NullFocusWatcher)

    @unittest.skipUnless(pywayland_available(), "needs python-pywayland")
    def test_start_without_display(self) -> None:
        w = WlrFocusWatcher(display_name="vibemapp-no-such-display")
        w.start()
        self.assertFalse(w.available())
        w.stop()


if __name__ == "__main__":
    unittest.main()
