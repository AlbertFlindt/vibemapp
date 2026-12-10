"""Focus sources for Smart Layers."""

from __future__ import annotations

import os

from ...desktop import GNOME, NIRI, OTHER, PLASMA, current_desktop
from .base import FocusWatcher, NullFocusWatcher
from .hyprland import HyprlandFocusWatcher, find_hyprland_instance
from .gnome import GnomeFocusWatcher
from .kwin import KWinFocusWatcher
from .niri import NiriFocusWatcher, find_niri_socket
from .wlr import WlrFocusWatcher, wlr_toplevel_supported


def create_focus_watcher(runtime_dir: str | None = None,
                         environ: dict[str, str] | None = None) -> FocusWatcher:
    """Pick the best available focus source.

    We use Hyprland if an instance socket exists or we're inside a Hyprland
    session, KWin in a Plasma session, our Shell extension on GNOME and niri's
    IPC in a niri session (or when a niri socket exists). Any other Wayland
    compositor that offers wlr-foreign-toplevel-management (Sway, river, labwc,
    Wayfire) gets the wlroots source. Otherwise we still return a Hyprland
    watcher when $XDG_RUNTIME_DIR/hypr exists, since it will reconnect once
    Hyprland starts, and fall back to a no-op watcher if not.
    """
    env = os.environ if environ is None else environ
    runtime = runtime_dir or env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    if (find_hyprland_instance(runtime, env.get("HYPRLAND_INSTANCE_SIGNATURE"))
            or env.get("HYPRLAND_INSTANCE_SIGNATURE")):
        return HyprlandFocusWatcher(runtime_dir=runtime,
                                    signature=env.get("HYPRLAND_INSTANCE_SIGNATURE"))
    if current_desktop(env) == PLASMA:
        return KWinFocusWatcher(script_dir=os.path.join(runtime, "vibemapp"))
    if current_desktop(env) == GNOME:
        return GnomeFocusWatcher()
    if current_desktop(env) == NIRI or find_niri_socket(runtime):
        return NiriFocusWatcher(runtime_dir=runtime, socket_path=env.get("NIRI_SOCKET"))
    if (current_desktop(env) == OTHER and env.get("WAYLAND_DISPLAY")
            and wlr_toplevel_supported(env["WAYLAND_DISPLAY"])):
        return WlrFocusWatcher(display_name=env["WAYLAND_DISPLAY"])
    if os.path.isdir(os.path.join(runtime, "hypr")):
        return HyprlandFocusWatcher(runtime_dir=runtime,
                                    signature=env.get("HYPRLAND_INSTANCE_SIGNATURE"))
    return NullFocusWatcher()


__all__ = ["FocusWatcher", "NullFocusWatcher", "GnomeFocusWatcher", "HyprlandFocusWatcher", "KWinFocusWatcher",
           "NiriFocusWatcher", "WlrFocusWatcher", "create_focus_watcher", "find_hyprland_instance"]
