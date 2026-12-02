# Other desktops: research and plan

Why the milestones in `ROADMAP.md` (3.0 Plasma, 4.0 GNOME, 5.0 wlroots) look the way they do.
Researched 2026-12-02; nothing here is tried on Plasma or GNOME yet. Move a section into
`docs/SPEC.md` once it's built.

## What is tied to Hyprland today

| Feature | Code | Plasma 6 | GNOME |
|---|---|---|---|
| Keyboard, Oryx, layout view, heatmap | `backend/`, hidraw, udev `uaccess` | works | works |
| Smart Layers focus | `backend/focus/hyprland.py`, `create_focus_watcher()` | KWin script | Shell extension |
| Steam games (pid environ, `steam_app_N`) | `backend/steam.py` | `window.pid` | `Meta.Window.get_pid()` |
| Overlay and pills (layer-shell) | `ui/overlay.py`, `ui/hold_pill.py` | KWin has wlr-layer-shell | Mutter has none |
| Overlay follows the focused monitor | `focusedmon>>` | `window.output.name` | n/a |
| Tray (SNI) | `tray/sni.py` | native | AppIndicator extension |
| Autostart hint | `ui/preferences.py` (Lua) | XDG autostart | XDG autostart |
| `--toggle-overlay` shortcut | Overlay page (Hyprland bind) | portal or settings | portal (GNOME 48+) or settings |

Rules match the class exactly (`smart_layers._class_matches`). KWin and GNOME report the Wayland
app id like Hyprland does; X11 class case may differ, hence the 3.0 matching item.

## No universal focus source
- No xdg-desktop-portal reports the focused window.
- wlr-foreign-toplevel-management: wlroots, Hyprland, niri. KWin declined it (KDE bug 502647);
  Mutter lacks it. Hence 5.0 only.
- ext-foreign-toplevel-list: a list without the activated state; KWin declined it (bug 483227).
- AT-SPI works on both without extensions but misses Wine/Proton and SDL games, and Chromium or
  Electron without accessibility on: it fails the "All Steam Games" case.
- X11 `_NET_ACTIVE_WINDOW` only sees X11 and XWayland windows.

The shared part is ours: one D-Bus contract that each desktop adapter feeds, so Python gets one
receiver and each desktop a small adapter.

## Plasma: KWin script loaded at runtime
- Vibemapp loads a bundled JS script through `org.kde.KWin /Scripting` (`loadScript`, `run`) and
  unloads it on quit; nothing for the user to install. xremap and kdotool work this way.
- The script connects `workspace.windowActivated` (Plasma 6; `clientActivated` was Plasma 5) and
  the window's caption changes, and calls `callDBus` with class, title, pid and `output.name`.
- Each instance writes its own bus name into the script, so `.Devel` and the installed app don't
  collide. Use a fully qualified service name: other forms can crash KWin (bug 494869).
- KWin restarts: watch the `org.kde.KWin` name owner and load the script again.

## GNOME: our own Shell extension
- Only code inside GNOME Shell can see the focused window (`Eval` is closed since GNOME 41).
- About 100 lines: `global.display` `notify::focus-window` plus title changes; it owns a bus name
  and emits signals (so dev and installed instances can both listen), with `GetFocus` and
  `ListWindows` for start-up.
- Upkeep: `shell-version` in `metadata.json` each GNOME release (every six months), and the
  occasional API break (the GNOME 45 ES-module port). Third-party extensions that answer "which
  window is focused" exist, but offer methods only (polling) and put us on someone else's
  schedule.
- After installing, GNOME Shell on Wayland only finds the extension after a new login.
- Overlay: possible later through the extension (keep a click-through window above, sticky and
  placed), which reverses "no overlay on GNOME"; spike first (ROADMAP, Later).

## Testing
- Headless `kwin_wayland --virtual` and `gnome-shell --headless` with software rendering can run
  the focus path in CI (start the desktop, open a window, see the event). An Arch container is
  needed for current versions; untried.
- A real machine is needed for the keyboard, Steam games, the overlay over fullscreen windows,
  several monitors and the extension login flow: one Arch install (VM with the keyboard passed
  through over USB, or a spare PC) with both Plasma and GNOME, picked at login.

## AppImage (Later)
- For: no sandbox, so hidraw, `/proc` (Steam), the Hyprland socket and KWin D-Bus work as today;
  it bundles a new enough libadwaita (the UI uses recent widgets such as `Adw.Sidebar`; the
  minimum version isn't checked).
- Against: bundles GTK4, libadwaita, PyGObject and Python (size, Mesa issues, an old build base);
  udev rules can't come with it (the app would install them via `pkexec` or show the command);
  the GNOME extension goes to the user's directory; no automatic updates.
- Flatpak stays out: its pid namespace breaks Steam detection for native games, and it needs
  `--device=all`.
