<p align="center">
  <img src="data/icons/hicolor/scalable/apps/io.github.albertflindt.Vibemapp.svg" alt="" width="128">
</p>

<h1 align="center">Vibemapp</h1>

<p align="center">
  A GNOME/libadwaita take on ZSA Keymapp for Linux, written in Python with PyGObject.<br>
  See your Oryx layout live, and let your keyboard switch layers when you switch apps.
</p>

<p align="center">
  <a href="https://github.com/AlbertFlindt/vibemapp/releases/latest"><img src="https://img.shields.io/github/v/release/AlbertFlindt/vibemapp?label=release" alt="Latest release"></a>
  <a href="https://github.com/AlbertFlindt/vibemapp/actions/workflows/ci.yml"><img src="https://github.com/AlbertFlindt/vibemapp/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="#license"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="License: GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#requirements">Requirements</a> ·
  <a href="#installation-arch-linux">Installation</a> ·
  <a href="#running-from-source">Running from source</a>
</p>

<p align="center">
  <img src="data/screenshots/layout.png" alt="Vibemapp's layout view, showing a Voyager layout with layer tabs">
</p>

| Feature | What it does |
|---|---|
| **Live Layout** | Your Oryx layout, the active layer and the keys you press, live. |
| **Smart Layers** | Switches the keyboard's layer when the focused app changes (Hyprland, KDE Plasma, GNOME, niri, Sway and other wlroots compositors). |
| **Overlay** | A see-through, click-through view of the layer you're on (Hyprland, KDE Plasma, niri, wlroots compositors). |
| **Trackpad and Trackball** | Shows what your ZSA Navigator does: fingers, scrolls, taps and clicks, live. |
| **Heatmap and Insights** | Opt-in key-press counts and finger load. Counts only, never what you type. |
| **Tray Icon** | Keeps Smart Layers running with the window closed. |

Vibemapp never flashes firmware or writes to the keyboard's EEPROM.

## Features

### Live Layout

Shows your Oryx layout with the keyboard's active layer and the keys you press, live.
Transparent keys show the key they fall through to. Hover a key for details.

### Smart Layers

Switches your keyboard's layer when the focused app changes. Rules can match one app, a
window-class regex or all Steam games, with a fallback layer for everything else. On Hyprland, rules can also
match the active workspace or the selected keyboard layout, whatever app has focus. Works on Hyprland, KDE Plasma 6 (through a
small KWin script Vibemapp loads by itself), GNOME 45+ (through the bundled GNOME Shell
extension: log out and back in after installing, then press Enable on the Smart Layers page),
niri (its IPC socket) and wlroots compositors such as Sway, river, labwc and Wayfire (through
`wlr-foreign-toplevel-management`; needs `python-pywayland`). Steam-game rules don't work on
wlroots compositors, which don't say which process a window belongs to.

**Hold Layer** (on the page, in the tray or from a [script](#status-bars-and-scripts)) keeps one
layer until you release it, whatever the rules say.

![Smart Layers rules for Firefox, kitty, Blender and all Steam games](data/screenshots/smart-layers.png)

### Overlay

A see-through, click-through drawing of the active layer that lights up the keys you press.
In "selected" mode it shows only while one of the layers you picked is active: hold your
symbols layer key and it appears, release it and it fades out. "Always" shows it on every
layer. It never takes focus, and it follows the focused monitor or stays on a fixed one.

<p align="center">
  <img src="data/screenshots/overlay-view.png" alt="The overlay on the Symbols layer over a text editor and a terminal, with F3 and { pressed">
</p>

- **Size** is a percentage of your keyboard's real size, so it looks the same on every
  monitor (computed from each monitor's physical width). It never takes more than 40 % of the
  screen's height, so on a laptop it's smaller than set.
- **Half spacing** moves the keyboard halves apart, up to the two corners of the screen edge.
- **Toggle** it from the tray ("Show Overlay") or with a key that runs
  `vibemapp --toggle-overlay`. On Hyprland, in `~/.config/hypr/keybindings.lua`:

  ```lua
  hl.bind("SUPER + O", hl.dsp.exec_cmd("vibemapp --toggle-overlay"))
  ```

  On KDE Plasma: System Settings › Keyboard › Shortcuts › Add New › Command or Script. On niri,
  in the `binds` section of `~/.config/niri/config.kdl`:

  ```kdl
  Mod+O { spawn "vibemapp" "--toggle-overlay"; }
  ```

  On Sway: `bindsym $mod+o exec vibemapp --toggle-overlay`.

<p align="center">
  <img src="data/screenshots/overlay.png" alt="Overlay settings with the Symbols and Media layers selected" width="600">
</p>

Needs `gtk4-layer-shell`: the overlay is a layer-shell surface (namespace `vibemapp-overlay`)
that sits above fullscreen windows and panels. Without the package the overlay is off, its
page says what to install, and the rest of Vibemapp works as usual. GNOME doesn't support
layer-shell, so the overlay isn't supported on GNOME yet; the Overlay page says so.

### Trackpad and Trackball

For a ZSA Navigator (trackpad or trackball). A live drawing shows your fingers on the round pad,
two-finger scrolls with a trail, taps as ripples and clicks, or the ball rolling. Turn on
**Show Pointer Activity** and the same small drawing appears on screen where held modifiers
show, so `Ctrl` + a scroll reads as a zoom; turn on **Show on Overlay** and it sits beside its
half of the keyboard (both need the overlay's `gtk4-layer-shell`, so not on GNOME yet; the live
drawing in the window works everywhere). Which half, and whether it's a trackpad or a trackball,
comes from your layout in Oryx. The page is greyed out on a keyboard without a Navigator.

<p align="center">
  <img src="data/screenshots/trackpad.png" alt="Trackpad page with a live two-finger scroll on the round pad" width="600">
</p>

### Heatmap

Opt-in key-press counts per key, layer and app, for today, the last 7 days or all time, and
presses per day. Only counts are stored, never what you typed.

![Heatmap of key presses over the last 7 days, with the top keys](data/screenshots/heatmap.png)

### Insights

Finger Load, from the heatmap counts: the share of key presses each finger takes, against a
comfortable share per finger, the split between your hands, and presses per day. Filter it by period and app.

<p align="center">
  <img src="data/screenshots/insights.png" alt="Insights page with the finger load chart and hand split" width="600">
</p>

### Tray Icon

Closing the window keeps Vibemapp, and Smart Layers, running in the tray. On GNOME the tray
needs the AppIndicator and KStatusNotifierItem Support extension. The menu shows the
keyboard and current layer, and toggles Smart Layers, Hold Layer and the overlay.

<p align="center">
  <img src="data/screenshots/tray.png" alt="Tray menu with the current layer, Hide Vibemapp, Smart Layers, Show Overlay, Preferences and Quit" width="260">
</p>

### Status Bars and Scripts

The running app tells and changes the layer from the command line:

| Command | |
|---|---|
| `vibemapp --layer` | Print the active layer, e.g. `2 Media` (`--json` for JSON) |
| `vibemapp --layer --watch` | The same, and a new line at every change |
| `vibemapp --layer 2`, `--layer next`, `--layer prev` | Switch, until Smart Layers next does |
| `vibemapp --hold-layer 2` | Switch and stay there; without a number, stay on the active layer |
| `vibemapp --release-layer` | Let Smart Layers choose again |
| `vibemapp --toggle-hold` | Hold the active layer, or release the held one |

A Waybar module (add `"custom/layer"` to a `modules-` list). Click for the next layer,
right-click to hold:

```json
"custom/layer": {
    "exec": "vibemapp --layer --watch --json",
    "return-type": "json",
    "escape": true,
    "on-click": "vibemapp --layer next",
    "on-click-right": "vibemapp --toggle-hold"
}
```

Style it with the classes `layer-0`, `layer-1`, …, `held` and `disconnected`. Other bars, such as
Noctalia, can run the same command. A Hyprland bind (`~/.config/hypr/hyprland.lua`):

```lua
hl.bind("SUPER + SHIFT + L", hl.dsp.exec_cmd("vibemapp --toggle-hold"))
```

Programs can use D-Bus directly: interface `io.github.albertflindt.Vibemapp.Layers` on
`io.github.albertflindt.Vibemapp`, object `/io/github/albertflindt/Vibemapp`
(`busctl --user introspect` lists it).

## Requirements

- A ZSA keyboard (Voyager, Moonlander, ErgoDox EZ or Planck EZ) running Oryx firmware.
- Arch Linux packages:
  - Runtime: `python python-gobject gtk4 libadwaita glib2`
  - Build: `meson git`
- Optional:
  - For Smart Layers, one of: `hyprland`, KDE Plasma 6 (`kwin`), GNOME 45+ (`gnome-shell`,
    with the bundled extension), `niri`, or a wlroots compositor (`sway`, `river`, `labwc`,
    `wayfire`) with `python-pywayland`.
  - A StatusNotifier tray host, for the tray icon: built into Plasma, Noctalia or Waybar on
    Hyprland, the AppIndicator extension on GNOME.
  - Steam, for Steam-game rules.
  - `gtk4-layer-shell`, for the overlay (Hyprland, Plasma, niri, wlroots; GNOME can't show it).

Nothing is installed from pip.

## Installation (Arch Linux)

<!-- When https://aur.archlinux.org/packages/vibemapp is live: delete these two lines, the
comment's closing line and the "Vibemapp isn't on the AUR yet" paragraph below.
Vibemapp is on the [AUR](https://aur.archlinux.org/packages/vibemapp). Install it with an AUR
helper, or with `makepkg` from the AUR repo:

```sh
paru -S vibemapp    # or: yay -S vibemapp
# without a helper:
git clone https://aur.archlinux.org/vibemapp.git && cd vibemapp && makepkg -si
```
-->

Vibemapp isn't on the AUR yet. Until it is, build the same package from this repository's
PKGBUILD, which builds the latest stable release (makepkg installs the dependencies):

```sh
sudo pacman -S --needed base-devel git
git clone https://github.com/AlbertFlindt/vibemapp.git
cd vibemapp/packaging/arch
makepkg -si
```

Unplug and replug the keyboard afterwards so the udev rules give you access to it. On GNOME,
log out and back in so GNOME Shell finds the bundled extension, then press Enable on the Smart
Layers page.

On KDE Plasma and GNOME, turn on Preferences › Start at Login. To start Vibemapp in the tray when
Hyprland starts, add this to `~/.config/hypr/autostart.lua`:

```lua
hl.on("hyprland.start", function () hl.exec_cmd("vibemapp --background") end)
```

On niri, add `spawn-at-startup "vibemapp" "--background"` to `~/.config/niri/config.kdl`; on
Sway, `exec vibemapp --background` to its config.

## Running from source

```sh
./run-dev.sh                    # real keyboard
VIBEMAPP_MOCK=1 ./run-dev.sh    # simulated keyboard
./check.sh                      # lint and tests (also needs desktop-file-utils and appstream)
```

`run-dev.sh` runs as a separate development app ("Vibemapp (Development)"), so it can run next
to an installed Vibemapp and uses the same rules and settings. With a real keyboard, quit the
installed one first (tray → Quit) so the two don't both switch layers, or use `VIBEMAPP_MOCK=1`.

## Changes

See [CHANGELOG.md](CHANGELOG.md) and the [releases](https://github.com/AlbertFlindt/vibemapp/releases).
What's planned: [ROADMAP.md](ROADMAP.md).

## License

Vibemapp is free software, licensed under the GNU General Public License, version 3 or
(at your option) any later version (GPL-3.0-or-later). The full text is in [LICENSE](LICENSE).
