# Changelog

All notable changes to Vibemapp. Each version is a tag and a GitHub release; the version at the
top marked "(unreleased)" is out as one pre-release (`vX.Y.Z-pre`), updated on every merge.

## 3.1.0 (unreleased)

### Added
- **The layer in your status bar and scripts.** `vibemapp --layer` prints the active layer, with
  `--watch` a new line at every change and with `--json` in the format Waybar reads. The README has
  a ready-made Waybar module. Programs can use the same over D-Bus.
- **Switch layers from the computer.** `vibemapp --layer 2`, `--layer next` and `--layer prev`,
  e.g. from a compositor bind.
- **Hold Layer** keeps one layer until you release it, whatever Smart Layers' rules say: on the
  Smart Layers page, in the tray menu, or with `--hold-layer`, `--toggle-hold` and
  `--release-layer`.
- **Smart Layers rules by workspace and keyboard layout** (Hyprland): e.g. workspace 3 → layer 2
  whatever app has focus, or another layer while the Danish layout is selected.
- **Presses per Day** on the Heatmap and Insights pages: a bar for each of the last 7 days, or
  with All Time up to 90 days, for the chosen layer and app.

## 3.0.0 (2026-12-11)

### Added
- **Smart Layers on niri and wlroots compositors.** On niri, Vibemapp follows the focused app
  through niri's IPC socket. On Sway, river, labwc, Wayfire and other wlroots compositors it
  uses their window list (`wlr-foreign-toplevel-management`) and needs the `python-pywayland`
  package. Steam-game rules don't work on wlroots compositors, because they don't say which
  process a window belongs to. On niri, the Overlay page shows the `config.kdl` line for a
  toggle key.
- On a desktop where Smart Layers can't work at all, its sidebar item is grayed out (with the
  reason as a tooltip), like Trackpad without a Navigator, instead of a page with a banner.
- **Key tester.** Test Keys in the Layout page's keyboard menu: press every key to see which
  were never pressed, and which chatter (two presses less than 50 ms apart).
- **Export the layout** as a PDF (a page per layer), PNG or SVG (all layers) from the same menu,
  in light colours for a cheat sheet or a bug report.
- **Import and export Smart Layers rules** as a JSON file from the Smart Layers page's menu, to
  move a rule set to another computer or share it. Import adds to or replaces your rules.

### Changed
- The overlay never takes more than 40 % of the screen's height. On a laptop screen a
  life-size keyboard covered most of it.

## 2.1.0 (2026-12-08)

### Added
- **Lighting page** (Voyager and Moonlander, Ctrl+7). Plays every RGB animation the keyboard's
  firmware offers on your own layout, in the order the Next Animation key steps through them, with
  the ones turned off in Oryx dimmed. Reactive effects light up as you type or click keys. It also
  lists the layers whose key colours replace the animation and the keys that change the lights.
  It is a preview only: it never changes the keyboard's lights.
- **Follow Keyboard** on the Lighting page: tell Vibemapp once which animation and colours the
  keyboard shows, and it keeps track as you press the keyboard's lighting keys (on any layer, with
  Shift reversing). It's an estimate: pick again whenever it drifts.
- **Find the Animation** on the Lighting page: answer a few questions about what the keyboard
  shows (does it move, react to keys, how many colours, what shape) and compare the few
  animations that match side by side. Picking one starts Follow Keyboard from it.
- **Danish translation.** Vibemapp follows your desktop's language; in Danish the whole app is
  translated, apart from the lighting animation names, which stay as Oryx shows them. Other
  languages can be added in `po/`.

### Fixed
- Find the Animation lists Riverflow under waves across the keyboard, where it looks to be, not
  under random.
- The Lighting preview matches the firmware more closely: Splash, Solid Splash and Nexus light
  only the ring around the pressed key instead of the whole keyboard, the Typing Heatmap no longer
  warms keys on the other half and cools at the keyboard's pace, and Pixel Flow starts full.
- The Arch package builds in a clean chroot and on any desktop: its tests run on their own
  hidden display, session bus and settings, and two timing-dependent tests no longer fail at random.

## 2.0.0 (2026-12-04)

### Added
- **Smart Layers on KDE Plasma 6.** Vibemapp loads a small KWin script by itself to see which
  app is focused; there's nothing to install or enable. Rules, Steam games, the running-app list
  and the overlay's follow-the-focused-monitor all work there. Preferences gain **Start at
  Login** outside Hyprland, and the Overlay page says where to add its shortcut on Plasma.
- **Smart Layers on GNOME 45+**, through a small GNOME Shell extension that comes with Vibemapp.
  After installing, log out and back in, then press **Enable** on the Smart Layers page. The
  overlay isn't supported on GNOME yet; the Overlay and Trackpad pages say so instead of asking
  for gtk4-layer-shell.

### Fixed
- Keys, apps and layers whose names contain `<` or `&` no longer log GTK markup warnings.
- Without an on-screen overlay (GNOME, or gtk4-layer-shell missing), the rule dialog no longer
  offers On-Screen Activity switches that do nothing, and the Trackpad page keeps its live view
  and explains only the on-screen part.
- Icons no longer show as a red "missing" square with icon themes that lack them, such as
  Breeze (Smart Layers, Overlay and Insights in the sidebar, the drag handle, Steam games).

### Changed
- The Arch package is ready for the AUR. It no longer claims to replace the old
  `keymappforlinux` package (it still conflicts with it), and installing it prints only the
  replug and autostart hints, because pacman already reloads the udev rules.

## 1.10.0 (2026-11-13)

### Added
- **Trackpad and trackball** (new sidebar page, named after your Navigator, grayed out without
  one): a live drawing of the round pad shows your fingers, two-finger scroll trails, tap
  ripples and clicks, or the trackball rolling. Optionally the same drawing shows on screen
  where held modifiers do (Ctrl + pad while you zoom), and beside its half on the overlay. The
  side and kind come from your layout in Oryx. A Smart Layers rule can turn it off.

## 1.9.0 (2026-10-30)

### Added
- **Click the focused app in Smart Layers** to edit the rule that matches it, or to add a rule
  for it with the app already picked. Back in the dialog still offers the other rule kinds,
  like All Steam Games.

## 1.8.0 (2026-10-30)

### Added
- **Held modifiers on screen** (Overlay page, Held Modifiers group, off by default): while you
  hold Ctrl, Alt, AltGr or Super, a key like the hold-action one shows them, then the key you
  press with them, e.g. `Ctrl+Shift+T`. Each new key replaces the last, and it fades out shortly
  after you let go. Mod-taps such as hold A = Ctrl count once held one tapping term, as the
  keyboard decides by default. Shift alone isn't shown, since that's typing capitals.
- **On-screen keys per Smart Layers rule:** each rule has Show Hold Actions and Show Held
  Modifiers switches, so e.g. the All Steam Games rule can keep both off while gaming.
- Hold actions and held modifiers each have their own Stay Visible and Fade Duration settings.
  Set both to 0 to make them disappear the moment you let go.

### Changed
- A hold action now stays on screen while its key is held, then for Stay Visible (default
  900 ms), instead of a fixed 900 ms. It no longer uses the overlay's Fade Duration.

## 1.7.0 (2026-10-30)

### Added
- The Layout page shows a banner when Oryx has changes that aren't flashed to the keyboard yet.
  The keys shown are still the ones on the keyboard, since Vibemapp loads the flashed revision.
- A warning banner when the layout shown isn't the revision flashed on the keyboard (for example
  offline with only another revision saved), so some keys may be wrong. "Try Again" reloads it.

## 1.6.4 (2026-10-30)

### Added
- The repository now includes the full GPL-3.0 license text in `LICENSE`, matching the
  GPL-3.0-or-later license the app and package already declare.

## 1.6.3 (2026-10-30)

### Changed
- The overlay screenshot shows the overlay on a desktop, over a text editor and a terminal.
- The simulated keyboard (`VIBEMAPP_MOCK=1`) uses the real Voyager key positions, so its thumb
  keys sit in a straight, tilted pair as on the keyboard. The Layout and Heatmap screenshots show this.

## 1.6.2 (2026-10-30)

### Changed
- New screenshots that match the current app: the sidebar with Overlay and Insights, the
  Overlay settings, and the tray menu with Show Overlay. A new screenshot shows the overlay itself.
- The README has a short overview at the top.

## 1.6.1 (2026-10-29)

### Changed
- The hold-action key follows the overlay's Appearance settings: its Opacity, Fade Duration,
  Size and Monitor, and it shows at the top of the screen when the overlay is anchored there.
- On the Overlay page, Hold Actions now comes before Appearance, so the features are together
  and Appearance and Keyboard Shortcut are at the bottom.

## 1.6.0 (2026-10-29)

### Added
- **Hold actions on screen** (Overlay page, Hold Actions group, off by default): when holding a
  key sends something, such as hold C for Ctrl+C, a key labelled "Ctrl+C", drawn like the
  overlay's keys, briefly appears near the bottom of the screen, above the overlay if it's
  shown there. It works without the overlay.
  Choose which keys show it under Keys. The keyboard doesn't report taps and holds, so
  Vibemapp tells them apart by timing, using each key's tapping term from Oryx (200 ms unless
  you changed it).

### Changed
- Hold actions with modifiers are labelled with them in the layout, e.g. ⌃C instead of C.

## 1.5.1 (2026-10-29)

### Changed
- The Insights screenshot shows the page as it is now, with Finger Load only.

## 1.5.0 (2026-10-29)

### Changed
- **Insights shows Finger Load only:** the load per finger against its comfortable share, and
  the hand split, with the same Period and App filters.

### Removed
- Same-finger pairs, reach, layer switches, the ergonomic score and Alternative Layouts on the
  Insights page, and the Record Key Pairs switch. Key pairs are no longer recorded; pairs
  recorded earlier stay on disk.

## 1.4.0 (2026-10-23)

### Added
- **Silent Layers** (Preferences, under Notify on Layer Changes): choose layers that never
  cause a layer change notification, such as a mouse layer the keyboard turns on when you
  touch the trackpad. While such a layer is on, switching windows only notifies when the
  layer really differs from the one you were on before it.

## 1.3.1 (2026-10-23)

### Fixed
- The Arch package depends on `python-cairo`. The overlay needs it, and without it Vibemapp
  could fail to start on systems where nothing else had installed it.

## 1.3.0 (2026-10-23)

### Added
- **Layer change notifications** (Preferences, Smart Layers group, off by default): when Smart
  Layers switches the layer, a desktop notification shows the layer's name and the app or
  Steam game it switched for, or that no rule matched and the fallback layer is used. Each
  notification replaces the previous one, and none appear while the Vibemapp window is active.

## 1.2.0 (2026-10-20)

### Added
- **Heatmap per app:** an App filter on the Heatmap page, next to Period and Layer. While
  heatmap recording is on, each key press is also counted for the focused app (its window
  class, or the game's name for Steam games; never window titles). Counts recorded before
  this version show under All Apps.
- **Insights page** (Ctrl+5): an ergonomic score of your typing, shown as its parts: load per
  finger and hand, same-finger pairs (target under 1%) with the worst pairs, reach and layer
  switches, then the total. Key-pair counting is a separate opt-in next to the heatmap one;
  it stores only which key position follows which, never what you type.
- **Alternative Layouts:** your typing scored on QWERTY, Colemak, Colemak-DH, Workman and
  Dvorak. Letters outside A–Z (Æ, Ø, Å…) and all other keys stay where they are. Vibemapp
  only suggests; it never changes your keyboard's layout.

## 1.1.4 (2026-10-13)

### Added
- **Fade Duration** setting on the Overlay page: how long the overlay takes to fade in, in
  milliseconds (default 200; fading out takes three quarters of it; 0 shows it at once).

### Fixed
- The overlay visibly fades in and out again. Since 1.1.3 it no longer closes its window to
  hide, so the compositor's own fade stopped applying and only a very short fade was left.
  Vibemapp now runs the fade itself, on any compositor.

### Changed
- The README and AppStream screenshot shows the whole Overlay page.

## 1.1.3 (2026-10-13)

### Fixed
- Hiding the overlay no longer takes keyboard focus away from another app's panel. Opening a
  shell's session menu (e.g. Noctalia) on a held layer and releasing the layer key used to
  leave the menu unresponsive. The overlay now stays in place, invisible and below all
  windows, instead of closing.
- The overlay no longer flashes the previous layer for a moment when it appears.

## 1.1.2 (2026-10-13)

### Fixed
- Smart Layers no longer undoes a layer you switched to by hand when the window title
  changes. Shells and terminals that set the title on every command used to snap the
  keyboard back to the app's layer. Switching to another app still applies its layer.

## 1.1.1 (2026-10-13)

### Fixed
- Smart Layers no longer switches layers while you hold keys. Holding a layer key and moving
  focus (e.g. Super+arrow on a system layer) used to apply the new window's layer or the
  fallback at once, which dropped the held layer. It now switches when you release the keys.

## 1.1.0 (2026-10-13)

### Added
- **Overlay:** a see-through, click-through drawing of the active layer that lights up the
  keys you press. It shows on the layers you pick (e.g. while you hold your symbols layer
  key) or always, and never takes focus.
  - Its own sidebar page (Ctrl+4) with a live preview: position, monitor (focused or
    fixed), size, half spacing, opacity and hide-when-idle.
  - Size is a percentage of the keyboard's real size, so it looks the same on every monitor.
  - Half spacing moves the keyboard halves apart, up to the two screen corners.
  - Toggle it from the tray ("Show Overlay") or with `vibemapp --toggle-overlay` bound to a
    Hyprland key.
  - Needs the optional `gtk4-layer-shell` package. Without it the Overlay page says what to
    install and the rest of Vibemapp works as before.

### Development
- `tests/ui/screenshot.py --overlay` renders the overlay on a test backdrop, and
  `--page overlay` renders its settings page.

## 1.0.2 (2026-10-12)

### Changed
- The tray menu shows the keyboard and current layer at the top, as a header.
- The tray's Show Vibemapp item becomes Hide Vibemapp while the window is open.
- The tray menu has a Preferences entry.

### Fixed
- A stale `last-page` setting left over from older versions is cleaned up once, automatically.
- Replaced deprecated GLib calls for file-descriptor and signal sources.

### Development
- `./run-dev.sh` runs as a separate app (`io.github.albertflindt.Vibemapp.Devel`, "Vibemapp
  (Development)" with a striped header), so it no longer just raises the installed window.
- A dev run on the real keyboard shows a banner while the installed app is also running,
  with a button to quit the installed one.
- New screenshot tools: `tests/ui/tray_menu_shot.py` renders the real tray menu, and
  `tests/ui/tooltip_shot.py` no longer moves the pointer (it stalled on Hyprland).
- Screenshots in the README and the AppStream metainfo.

## 1.0.1 (2026-10-10)

- Transparent keys are shown in the layout view, with the key they fall through to.
- The package no longer includes stale tray bytecode.

## 1.0.0 (2026-10-10)

- First stable release.

## 0.3.1 (2026-10-10)

- Simpler Add Rule choices; All Steam Games uses the Steam icon.
- No more deprecation warnings when building the package.

## 0.3.0 (2026-10-10)

- Smart Layers rule for all Steam games at once.
- Advanced rules that match window classes with a regular expression, with a live preview.
- Steam games are recognised by their Proton window class or by the game ID Steam gives native games.
- The Hyprland autostart hint uses the Lua configuration syntax.
- The window always opens on the Layout page.

## 0.2.0 (2026-10-10)

KeyMapp for Linux is now called Vibemapp. Your settings and Smart Layers rules are carried
over automatically.

- New Heatmap page: opt-in per-key press counts for today, the last 7 days or all time,
  per layer, with your most used keys.
- Tray icon: closing the window keeps Vibemapp in the tray, with quick access to Smart Layers
  and the current layer.
- Key tooltips follow the pointer from key to key.

## 0.1.0 (2026-10-09)

- First release, with Smart Layers for Hyprland and a live layout viewer.
