"""Start at login through an XDG autostart entry (Plasma, GNOME and most
desktops; Hyprland ignores them, so the Preferences show a config snippet there).

The entry is ``$XDG_CONFIG_HOME/autostart/io.github.albertflindt.Vibemapp.desktop``
and runs ``vibemapp --background``. It always names the installed app, also
from a dev run.
"""

from __future__ import annotations

import os

from gi.repository import GLib

from ..appid import BASE_APP_ID

ENTRY = f"""[Desktop Entry]
Type=Application
Name=Vibemapp
Comment=Start Vibemapp in the background
Exec=vibemapp --background
Icon={BASE_APP_ID}
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
"""


def entry_path(config_dir: str | None = None) -> str:
    return os.path.join(config_dir or GLib.get_user_config_dir(), "autostart",
                        f"{BASE_APP_ID}.desktop")


def is_enabled(config_dir: str | None = None) -> bool:
    """True when our entry exists and isn't switched off (``Hidden=true``)."""
    try:
        with open(entry_path(config_dir), encoding="utf-8") as f:
            lines = [line.strip() for line in f]
    except OSError:
        return False
    return "Hidden=true" not in lines and "X-GNOME-Autostart-enabled=false" not in lines


def set_enabled(enabled: bool, config_dir: str | None = None) -> None:
    """Write or remove the entry. Raises ``OSError`` if that fails."""
    path = entry_path(config_dir)
    if not enabled:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(ENTRY)
    os.replace(tmp, path)
