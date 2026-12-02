# Progress / handoff

**Last updated:** 2026-11-13. **Latest release:** 1.10.0 (details in `CHANGELOG.md`).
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
- Heatmap: counts land on the right keys (2026-10-13).
- Heatmap per app and Insights recording (2026-10-18).
- Tray (Noctalia), migration from `keymappforlinux`, dev app ID.
- Trackpad (1.10): live fingers, taps and two-finger scroll on the Voyager's Navigator; its side
  and kind from Oryx's `navigators`; the page and pill in daily use.

**Not verified:**
- Trackpad/trackball (1.10): a physical pad click and the overlay pad's position against the real
  board. The trackball is unseen: Oryx's kind name `"trackball"`, its mouse-interface reports and
  two Navigators at once are assumed.
- Steam game focus with a real game running (unit tests only).
- Moonlander, ErgoDox EZ and Planck EZ: geometry and key order come from QMK data; thumb-key
  angles are estimates.
- Overlay with fractional monitor scaling, and the overlay on a Planck (no halves).
- Layout sync banners (1.7.0): that the firmware serial's revision equals Oryx's revision `hashId`
  is assumed (fetching by it and the cache already rely on it), and the newest-revision query
  wasn't run against the live Oryx API (blocked in the cloud session). Check with an unflashed edit.
- A changed layout-wide tapping term: Oryx's `config` holds only non-default settings and no
  layout with a custom term has been seen, so its name there (`tappingTerm`) is a guess. Check
  the cached layout JSON after changing it in Oryx. Per-key terms are verified to exist.

## Next steps
The immediate ones. The milestones after them are in `ROADMAP.md`.
1. Check the Voyager items under "Not verified" above.
2. Publish on the AUR: an AUR account with an SSH key, then `packaging/arch/aur-publish.sh --push`.
   Sign-up was closed on 2026-12-02 (spam and malware cleanup); Arch account support can create one.
3. Ask for feedback (where and how: `ROADMAP.md`, 2.0).

## Decisions
- **Vibemapp owns the overlay's behaviour, not the compositor:** e.g. the fade is our own
  animation with a setting, rather than Hyprland's layer animations.
- **Insights is Finger Load only** (2026-10-29): the score, same-finger pairs, reach, layer
  switches and Alternative Layouts didn't earn their place. Their backend stays (additive contract); pair recording is off.
- **Overlay requires gtk4-layer-shell, no fallback window:** the app stays lean with
  optional packages, as long as the UI says what to install.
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
- **Distribution, if any, is the AUR** (2026-10-18): no AppImage or Flatpak (GTK4 bundling; the sandbox
  blocks hidraw, the Hyprland socket and `/proc` for Steam). `appstreamcli` is an optional lint in `check.sh`.
- **PKGBUILD in `packaging/arch/`:** `makepkg -c/-C` deletes `./src`, which at the repo root was our code.
- **System Python, PyGObject and libadwaita:** nothing from pip, no Rust toolchain.
- **Hyprland only as focus source:** it's the target desktop. `FocusWatcher` is pluggable.
- **No flashing or EEPROM writes:** by design; the command allow-list enforces it.
- **`uaccess` udev rules instead of ZSA's `plugdev` group:** no group membership needed.
- **Restore layer 0 on exit:** otherwise the keyboard stays on the last app's layer.
- **Fallback layer defaults to "Don't change":** least surprising for a new layout.
- **Ignore our own window's focus:** opening Vibemapp to edit rules shouldn't reset the layer.
- **Auto-connect is a service property:** the UI binds it to GSettings, so there's one policy.
- **Renamed to Vibemapp with full migration:** a complete rename, nothing left under the old name.
- **Heatmap is opt-in and stores counts only:** privacy; typing can't be reconstructed.
- **Per-app heatmap counts are part of the heatmap opt-in** (window class or Steam game, never
  titles); `days` stays the all-apps total so old files load unchanged.
- **Ergo score gets its own Insights sidebar page**; the Heatmap page only gains the App filter.
- **No rule-based coach** (dropped 2026-10-20 after trying it on a Voyager). It
  suggested odd swaps (O↔Æ, Shift↔U); even restricted to non-letter keys it wasn't useful. Letters are
  compared as whole well-known layouts instead (Alternative Layouts), with Æ Ø Å kept in place.
- **Close hides to the tray:** Hyprland has no minimise.
- **Steam detection also reads the process environment:** a class regex misses native games.
- **Single-game Steam picker removed:** too Steam-focused. "All Steam Games" stays.
- **Transparent keys fall through to the base layer only** (`transparency.BASE_ONLY`): set-layer is
  `layer_move` (only target and base active), and LT/MO layers are reached from the base. A full
  stack walk showed misleading blanks. Switch in `KeyboardView.set_layer` if that changes.
- **Always open on the Layout page:** `last-page` was removed.
- **Tray menu**: status header / Show|Hide Vibemapp / Smart Layers / Show Overlay
  / Preferences / Quit. No mnemonics.
- **Dev-run conflict is a warning, not a block:** banner with "Quit Installed App".

## Known issues / dead ends
- **GSettings dead end:** `Gio.Settings.new_full(schema, None, old_path)` aborts on a fixed-path
  schema. Migration and obsolete-key cleanup use a relocatable copy (`ui/settings.py` `_relocatable_schema()`).
- **Overlay must never unmap to hide:** Hyprland then moves keyboard focus off other layer-shell
  panels (found with Noctalia's session menu). It parks on BACKGROUND instead (`ui/overlay.py`).
- **Test-teardown dead end:** `Gio.TestDBus` stalled 30 s on teardown. Tray tests use a private `dbus-daemon`.
- **Screenshots:** no grim or screenshot portal. GTK renders pages, `tray_menu_shot.py` draws the real
  dbusmenu layout, `tooltip_shot.py` calls `do_query_tooltip` (synthetic pointer warps stall on Hyprland),
  and the overlay is drawn over a test backdrop. None are captures of the real compositor.
- **Dev and installed side by side:** with the real keyboard both drive Smart Layers. The warning banner
  lives in the window, so a dev run in the tray with no window doesn't warn. Accepted for a dev tool.
- **No `.Devel` desktop file or icon:** fine on Hyprland and Noctalia; GNOME Shell wouldn't match it.
