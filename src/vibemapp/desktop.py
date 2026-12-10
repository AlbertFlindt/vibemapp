"""Which desktop we run on (no GTK imports, shared by backend and UI).

The focus source and a few UI hints (autostart, overlay shortcut) depend on it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

HYPRLAND = "hyprland"
PLASMA = "plasma"
GNOME = "gnome"
NIRI = "niri"
OTHER = "other"


def current_desktop(environ: Mapping[str, str] | None = None) -> str:
    """``HYPRLAND``, ``PLASMA``, ``GNOME``, ``NIRI`` or ``OTHER``, from the session's environment."""
    env = os.environ if environ is None else environ
    desktops = env.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    if env.get("HYPRLAND_INSTANCE_SIGNATURE") or "HYPRLAND" in desktops:
        return HYPRLAND
    if "KDE" in desktops or env.get("KDE_FULL_SESSION") == "true":
        return PLASMA
    if "GNOME" in desktops:      # also Ubuntu's "ubuntu:GNOME"
        return GNOME
    if "NIRI" in desktops or env.get("NIRI_SOCKET"):
        return NIRI
    return OTHER


__all__ = ["HYPRLAND", "PLASMA", "GNOME", "NIRI", "OTHER", "current_desktop"]
