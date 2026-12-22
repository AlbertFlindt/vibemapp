# Progress / handoff

**Last updated:** 2026-12-22. **Latest release:** 3.0.0 (details in `CHANGELOG.md`).
How things work: `docs/SPEC.md`.

## Current state

**Verified on hardware (Voyager, Hyprland 0.56, two monitors):**
- Detection, Oryx handshake, layout fetch ("Flindt 1.1", 4 layers) and offline cache.
- Live layer display and live key presses (KEYDOWN/KEYUP arrive in real time).
- Smart Layers: app, window-class regex and all-Steam-games rules, fallback layer, layer 0
  restored on quit/SIGTERM.
- Transparent keys in the layout view.
- Overlay: click-through, key highlighting, follow-focused and fixed monitor, physical size on
  both monitors, half spacing, SUPER+O `--toggle-overlay` bind with the installed package.
- Heatmap per key, per app and Insights recording. Steam game focus with a real game.
- Tray (Noctalia), migration from `keymappforlinux`, dev app ID. Moonlander geometry and key order.
- Smart Layers with a Moonlander on Plasma 6.8 and GNOME 51.2 (2026-12-04): rule → layer 1,
  fallback → 0; on GNOME also the banner states, Enable, title and pid (extension from the repo).
- Trackpad and trackball (1.10): Navigator input, side and kind, the page, pill and overlay pad.

**Not verified:**
- ErgoDox EZ and Planck EZ: geometry and key order come from QMK data; thumb-key angles are
  estimates. Needs someone who owns one.
- Plasma: Steam games, Start at Login, overlay monitor follow, and Plasma 5.
- GNOME: screen lock (extension `bye`/re-enable), the installed package, and GNOME 45–50.
- Overlay with fractional monitor scaling, and the overlay on a Planck (no halves).
- Layout sync banners (1.7.0): that the firmware serial's revision equals Oryx's revision `hashId`
  is assumed (fetching by it and the cache already rely on it), and the newest-revision query
  wasn't run against the live Oryx API (blocked in the cloud session). Check with an unflashed edit.
- niri and wlroots focus sources: basic Smart Layers use in real niri 26.04 and Sway 1.12
  sessions with default configs (2026-12-10); rules beyond a simple app rule, the window list
  and monitor follow not checked there. labwc only headless, river and Wayfire not at all. The overlay showed there, too big on the laptop; the 40 % height cap isn't tried on it yet. Start at Login writes an XDG autostart entry,
  which niri and Sway don't run by themselves (README gives their config lines instead).
- 3.1 in a real Hyprland session with the keyboard (built against a mock and a fake socket):
  workspace and keyboard layout rules (the ZSA keyboard's name in `j/devices` is assumed),
  Hold Layer, and `--layer --watch --json` in Waybar and Noctalia.
- AUR: a real clean-chroot build, the SSH push, and installing with paru or yay.
- Key tester chatter: event times are taken when `key-event` reaches the main loop, so a
  delayed batch could make two real presses look closer than they were. Test with a real
  double tap and a known bad switch.
- A changed layout-wide tapping term: Oryx's `config` holds only non-default settings and no
  layout with a custom term has been seen, so its name there (`tappingTerm`) is a guess. Check
  the cached layout JSON after changing it in Oryx. Per-key terms are verified to exist.

## Next steps
1. Use the 3.1 features on Hyprland for a few days; then 4.0.0 can be released (every item is done).
2. Check the remaining items under "Not verified" above.

## Decisions
- **Vibemapp owns the overlay's behaviour, not the compositor** (e.g. our own fade animation).
- **Insights is Finger Load and Presses per Day**: the other metrics didn't earn their place. Their
  backend stays (additive contract); pair recording is off.
- **Hold lives in the service, not saved**: every way to set it agrees, and a forgotten hold
  can't outlast the keyboard. `--layer N` doesn't hold, so a script can't switch off Smart Layers.
- **Workspace and layout rules go above app rules** when added: below them they'd rarely apply.
- **The command line never starts the app**: a status bar would otherwise bring it back after Quit.
- **Overlay requires gtk4-layer-shell, no fallback window**, as long as the UI says what to install.
- **Overlay settings live on their own sidebar page**, not in Preferences: it has many tweaks.
- **Hold actions show as an on-screen pill, not a desktop notification** (2026-10-29): holding
  C for Ctrl+C happens every few seconds; a notification would pile up and may play a sound.
  The firmware never says tap or hold, so it's inferred from tap-dance timing (SPEC 4.3.1).
  Its settings sit on the Overlay page (same layer-shell requirement). Not verified on hardware.
- **Held modifiers share the hold-action pill** (2026-10-30): one surface, so the two never
  overlap. It stays up while modifiers are held, shows the last key pressed with them, and lingers
  for its Stay Visible time after release. Mod-taps count once held a tapping term (what QMK
  decides by default; a quick home-row Ctrl+C released within the term is missed). Shift alone is
  typing, so it never shows. Not verified on hardware.
- **Pills: own timing, off per Smart Layers rule** (2026-10-30): each pill has its own
  Stay Visible (after release, 0 = at once) and Fade Duration, not the overlay's fade. Per-rule
  switches (not per layer) turn them off, e.g. Ctrl isn't wanted while gaming.
- **Overlay shows whenever a selected layer is active**, not only while a layer key is held.
- **Overlay size is % of the real keyboard size** (same look on every monitor), default 80;
  half spacing is a 0–100 % value, not a toggle.
- **PKGBUILD builds the GitHub tag, not the working tree:** reproducible packages. Tag and push
  before `makepkg`; use `./run-dev.sh` for untagged work.
- **Distribution is the AUR, no AppImage or Flatpak:** GTK4 bundling, and the sandbox blocks
  hidraw, the Hyprland socket and `/proc` for Steam.
- **System Python, PyGObject and libadwaita:** nothing from pip, no Rust toolchain.
- **Plasma focus is a KWin script Vibemapp loads itself**, reporting to our unique bus name:
  nothing to install, dev and installed apps get one each. KWin has no focus stream for clients.
- **GNOME focus is our own Shell extension**, shipped and enabled from the banner: Mutter exposes nothing else.
- **Start at Login is an XDG autostart entry** except on Hyprland, which ignores them.
- **No flashing or EEPROM writes:** by design; the command allow-list enforces it.
- **Lighting is a preview, not a remote:** no LED writes, nothing to read; Follow Keyboard estimates.
- **`uaccess` udev rules instead of ZSA's `plugdev` group:** no group membership needed.
- **Restore layer 0 on exit:** otherwise the keyboard stays on the last app's layer.
- **Fallback layer defaults to "Don't change":** least surprising for a new layout.
- **Heatmap is opt-in and stores counts only:** privacy; typing can't be reconstructed.
- **Per-app heatmap counts are part of the heatmap opt-in** (window class or Steam game, never
  titles); `days` stays the all-apps total so old files load unchanged.
- **No rule-based coach** (dropped 2026-10-20 after trying it on a Voyager). It
  suggested odd swaps (O↔Æ, Shift↔U); even restricted to non-letter keys it wasn't useful. Letters are
  compared as whole well-known layouts instead (Alternative Layouts), with Æ Ø Å kept in place.
- **Steam detection also reads the process environment:** a class regex misses native games.
- **Single-game Steam picker removed:** too Steam-focused. "All Steam Games" stays.
- **Transparent keys fall through to the base layer only** (`transparency.BASE_ONLY`): set-layer is
  `layer_move` (only target and base active), and LT/MO layers are reached from the base. A full
  stack walk showed misleading blanks. Switch in `KeyboardView.set_layer` if that changes.
- **Dev-run conflict is a warning, not a block:** banner with "Quit Installed App".

## Known issues / dead ends
- **GSettings dead end:** `Gio.Settings.new_full(schema, None, old_path)` aborts on a fixed-path
  schema. Migration and obsolete-key cleanup use a relocatable copy (`ui/settings.py` `_relocatable_schema()`).
- **Overlay must never unmap to hide:** Hyprland then moves keyboard focus off other layer-shell
  panels (found with Noctalia's session menu). It parks on BACKGROUND instead (`ui/overlay.py`).
- **Test-teardown dead end:** `Gio.TestDBus` stalled 30 s on teardown. Tray tests use a private `dbus-daemon`.
- **Dev and installed side by side:** with the real keyboard both drive Smart Layers. The warning banner
  lives in the window, so a dev run in the tray with no window doesn't warn. Accepted for a dev tool.
- **No `.Devel` desktop file or icon:** fine on Hyprland and Noctalia; GNOME Shell wouldn't match it.
