# Vibemapp — design specification

How Vibemapp works today, by feature. Release history is in `CHANGELOG.md`; open work and
the reasons behind decisions are in `PROGRESS.md`.

## 1. Goal and scope
A native, GNOME-styled Linux replacement for ZSA Keymapp, for ZSA keyboards (Voyager,
Moonlander, ErgoDox EZ, Planck EZ) running Oryx firmware.

- **In scope:** live layout view, Smart Layers (per-app layer switching), layout overlay,
  opt-in heatmap, tray icon, device handling, Arch packaging.
- **Out of scope:** firmware flashing, EEPROM writes, layout editing, Keymapp's gRPC API,
  focus sources other than Hyprland, KWin, GNOME Shell, niri and wlr-foreign-toplevel.

## 2. Architecture

```
 Hyprland .socket2.sock ──► HyprlandFocusWatcher ─┐
 KWin script ─D-Bus─────► KWinFocusWatcher ─────┤
 GNOME Shell extension ─► GnomeFocusWatcher ────┤
 niri IPC socket ───────► NiriFocusWatcher ─────┤
 wlr-foreign-toplevel ──► WlrFocusWatcher ──────┴─focus/monitor──► SmartLayersEngine ──set-layer──► OryxConnection ──► /dev/hidrawN
                                                                       ▲ rules (JSON per layout)          │ LAYER/KEYDOWN/KEYUP events
 sysfs / hidraw hotplug ──► DeviceMonitor ──────────────────────────┐   │                                  ▼
 Oryx GraphQL / cache ──► LayoutRepository ──────────────────────► ZsaKeyboardService (KeyboardService) ──signals──► UI, tray, overlay,
                                                                                                                       LayerBus (D-Bus) ◄── vibemapp --layer
```

- **The contract** is `src/vibemapp/models.py` + `service.py`. The UI only talks to a
  `KeyboardService`: `backend/zsa_service.py` (real) or `mock_service.py` (simulated,
  `VIBEMAPP_MOCK=1`). Every signal is emitted on the GLib main loop.
- Contract and rules-JSON changes are additive and backward compatible.
- UI: libadwaita, `Adw.ApplicationWindow` → `Adw.NavigationSplitView`. The sidebar pages are
  **Layout**, **Smart Layers**, **Heatmap**, **Overlay**, **Insights** and **Trackpad** (Ctrl+1–6;
  4.3.3). The window always opens on Layout. The header has a device menu and the primary menu (Preferences, Keyboard
  Shortcuts, About). Errors show as `Adw.Toast`s.
- Icons are Adwaita names. `ui/icons/` holds copies of the ones other themes (Breeze) lack, on
  the icon search path as a hicolor fallback; the user's theme still wins. Add a copy there when
  using an Adwaita-only icon.
- App lifecycle, tray and actions live in `main.py`. Settings are GSettings
  (`io.github.albertflindt.Vibemapp`, fixed path).
- **Translations** (gettext domain `vibemapp`): Python strings in `_()`/`ngettext()` from
  `ui/i18n.py` (backend: `backend/_i18n.py`), both built on `vibemapp/i18n.py`. It finds the
  catalogues in `$VIBEMAPP_LOCALEDIR` (`run-dev.sh` compiles `po/*.po` into `build-dev/locale/`),
  else `$prefix/share/locale` next to `$VIBEMAPP_PKGDATADIR`, else the system default, and binds
  the C domain there too, because GtkBuilder translates the `.ui` templates
  (`<interface domain="vibemapp">`) through C gettext. That needs a non-C locale: `LANGUAGE=da`
  alone works for Python strings but not for the templates under `LANG=C`. `po/POTFILES` lists
  every file with strings, including the desktop file, metainfo (release notes are
  `translate="no"`) and the GSettings schema; `po/LINGUAS` the languages (Danish). meson
  compiles and installs the `.mo` files and merges the translations into the desktop file and
  metainfo. `build-aux/po_check.py` (in `check.sh`) fails when POTFILES misses a file, a `.po`
  doesn't pass `msgfmt --check` or `po/vibemapp.pot` is stale; `--update` regenerates the `.pot`
  and merges it into every `.po`. Lighting animation names are left in English, as Oryx shows them.
- Dev runs (`./run-dev.sh`, `VIBEMAPP_DEVEL=1`) use app ID `io.github.albertflindt.Vibemapp.Devel`
  and share config, cache and GSettings with the installed app.

## 3. Device and protocol

### 3.1 Device enumeration
- Walk `/sys/class/hidraw/*/device/uevent` and match `HID_ID` vendor `00003297` (ZSA) or the
  legacy ErgoDox EZ `0000FEED`. Product IDs map to `KeyboardModel` (Voyager: 0x1977).
- A board exposes several hidraw nodes. The raw-HID one has Usage Page 0xFF60, Usage 0x61 in
  its `report_descriptor`.
- The other nodes of the same USB device are its siblings (`devices.pointer_interfaces`), classed
  by descriptor (`pointer.classify`): a touchpad (Digitizer 0x0D / Touch Pad 0x05 application), a
  mouse (0x01 / 0x02) or other. A node with a keyboard collection is always "other": it carries
  typed keys and is never opened. The `uaccess` rule already covers every ZSA hidraw node.
- Hotplug via `Gio.FileMonitor` on `/dev`, with a polling fallback.
- Access comes from `data/udev/50-zsa.rules` (`uaccess`), not a `plugdev` group.

### 3.2 Oryx raw-HID protocol
The full, verified notes are in the `backend/oryx.py` module docstring. The source is
`zsa/qmk_modules` `oryx/oryx.c`, pinned by `zsa/qmk_firmware` branch `firmware25`
(protocol version 0x05). The essentials:
- 32-byte reports. Write a leading `0x00` report number; replies end at `0xFE`, and bytes
  after it are garbage.
- `GET_FW_VERSION` works unpaired and returns `<layoutHashId>/<revisionHashId>`.
- `PAIRING_INIT` pairs at once (RAM flag only). Older firmware that asks for key presses
  counts as "Oryx not available".
- `SET_LAYER(1, n)` is `layer_move(n)`. Returning to base is `SET_LAYER(1, 0)`.
- While paired the keyboard sends `LAYER` on every highest-layer change (including holding
  MO/LT keys) and `KEYDOWN`/`KEYUP` with **col, then row**.
- The keyboard keeps its layer when the host goes away.
- **Safety:** `oryx.ALLOWED_COMMANDS` only allows fw version, pairing, set-layer and protocol
  version. Nothing touching LEDs, EEPROM or the bootloader can be encoded.
- Key index order is the whole left half, then the right half (not QMK's row interleave).
  Geometry, layouts, key events, heatmap and overlay all use it.

### 3.3 Layout fetch
- Oryx GraphQL `https://oryx.zsa.io/graphql`, by layout hash, geometry and revision.
- QMK/Oryx keycodes map to short labels; tap and hold labels; layer titles and colours. A hold
  with modifiers is labelled with them (`⌃C`), and `KeyBinding.hold_combo` names a hold that
  sends a key (`Ctrl+C`; empty for layer keys, mod-taps and lone modifiers).
- Tapping terms: each key object's `tappingTerm` (`KeyBinding.tapping_term_ms`) and the
  revision's `config` JSON (`Layout.tapping_term_ms`). `config` holds only settings changed from
  Oryx's defaults; the name of a changed global term in it (`tappingTerm`) is a guess, since no
  layout with one has been seen. Unset means QMK's 200 ms.
- **Navigators:** the revision's `navigators` JSON names the ZSA Navigator per half, `null` without
  one (checked 2026-11-13 on Oryx's default layouts), e.g. `{"right": {"kind": "trackpad",
  "automouseTime": 400, ...}}`. Only side and `kind` become `Layout.navigators` (left first);
  `Layout.navigators_known` is False when the field is missing. `"trackball"` as a kind is assumed
  (none seen); unknown sides and kinds are skipped. The other fields are Navigator settings, such
  as `automouseTime` (the firmware's auto mouse layer, switched on when the pad moves); not modelled.
- Cached at `$XDG_CACHE_HOME/vibemapp/layouts/<layout>-<revision>.json` and used offline. A cached
  revision is never fetched again, except one cached before `navigators` was queried (no key in it):
  fetched once and rewritten; offline or when that fails, the old copy is used as it is.
- **Flashed revision:** the layout is fetched by the revision in the firmware's serial
  (`GET_FW_VERSION`), so the view shows what's on the keyboard, not Oryx's newest edits. After a load,
  `KeyboardService.get_layout_sync()` (`models.LayoutSync`, signal `layout-sync-changed`) compares the
  flashed revision with the shown one (`oryx_api.layout_sync`). When they match, one small query
  (`LATEST_REVISION_QUERY`, never cached) asks Oryx for its newest revision. The Layout page shows a
  banner for `ORYX_NEWER` (Oryx has unflashed changes; the keys shown are right) and for `NOT_FLASHED`
  (Oryx sent another revision, or offline with only another one cached; "Try Again" reloads).
  Offline or without a firmware revision there is no banner. Checked once per load; flashing
  reconnects the keyboard, which loads again.
- **Transparent keys:** Oryx stores them as all-null key objects (`KC_TRNS` counts too,
  `KC_NO` doesn't); `KeyBinding.transparent` marks them. They fall through to the base layer
  only (`ui/transparency.py`), because set-layer is `layer_move`.
- Board geometry for all four models is in `backend/geometries.py` (from QMK data; only the
  Voyager is checked on hardware).

### 3.4 Focus source (Hyprland)
- Sockets live in `$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/`. The env var may be
  unset, so the code globs `$XDG_RUNTIME_DIR/hypr/*/` and picks the newest live socket.
- Events from `.socket2.sock`: `activewindow>>class,title` (split on the first comma only),
  `activewindowv2>>`, `closewindow>>`, empty class for no focus, and `focusedmon>>` /
  `focusedmonv2>>` for the overlay's monitor.
- Read-only queries on `.socket.sock`: `j/clients`, `j/activewindow`, `j/monitors`,
  `j/workspaces`, `j/devices`. Vibemapp never changes Hyprland state.
- **Active workspace** (3.1, for workspace rules): the focused monitor's `activeWorkspace.name` in
  `j/monitors`, or its `specialWorkspace.name` (`special:magic`) while one is open. Asked again on
  `workspace`, `activespecial`, `renameworkspace`, `moveworkspace` and `focusedmon`; the events
  are only triggers, since their payload (name or address) differs between Hyprland versions.
- **Keyboard layout** (3.1): `activelayout>>KEYBOARD,LAYOUT` (split on the first comma only),
  initially `active_keymap` in `j/devices`. Hyprland keeps a layout per keyboard: the ZSA
  keyboard's counts (by name), else the main keyboard's, e.g. behind a key remapper. The layouts
  to choose from are that keyboard's `layout`/`variant` codes, named from
  `/usr/share/X11/xkb/rules/evdev.lst` (`focus/xkb.py`).
- Both are reported by `FocusWatcher.desktop-state-changed`, and only by sources with
  `REPORTS_DESKTOP_STATE` (Hyprland).
- Reconnects with backoff. `FocusWatcher` is the base class for every focus source.
- Hyprland config is Lua (`hl.on`, `hl.exec_cmd`, `hl.bind`, `hl.dsp.exec_cmd`).
- **Which source** (`focus.create_focus_watcher`, `desktop.current_desktop`): Hyprland when an
  instance socket or `HYPRLAND_INSTANCE_SIGNATURE` exists, else KWin when `XDG_CURRENT_DESKTOP`
  has `KDE` (or `KDE_FULL_SESSION=true`), else GNOME Shell when it has `GNOME`, else niri when it
  has `niri`, `NIRI_SOCKET` is set or a live `$XDG_RUNTIME_DIR/niri.*.sock` exists, else (any
  other desktop with `WAYLAND_DISPLAY`) wlroots when the compositor advertises
  `zwlr_foreign_toplevel_manager_v1` (one short Wayland connection, only with python-pywayland),
  else Hyprland when `$XDG_RUNTIME_DIR/hypr` exists (it reconnects once Hyprland starts), else none.

### 3.4.1 Focus source (KDE Plasma / KWin)
- KWin has no focus stream for clients, so `backend/focus/kwin.py` writes a JS KWin script to
  `$XDG_RUNTIME_DIR/vibemapp/<plugin>.js` and loads it over `org.kde.KWin /Scripting`
  (`org.kde.kwin.Scripting`: `unloadScript` (a copy left by a crash), `loadScript(path, plugin)`,
  `start`). Plugin `vibemapp-focus`, or `vibemapp-focus-devel` for the dev app ID, so both can run.
- The script calls `Event(s json)` on our **unique** bus name at
  `/io/github/albertflindt/Vibemapp/KWinFocus` (`io.github.albertflindt.Vibemapp.KWinFocus`) with
  `callDBus`. The JSON events and the state they build are shared with GNOME
  (`focus/events.py`, `EventFocusWatcher`): `focus` (`class`, `title`, `pid`, `output`; on
  `windowActivated` and once at start), `title` (the active window's caption), `output` (it moved
  monitor), `windows` (normal windows, topmost first, on add/remove; `list_running_apps` returns
  these) and `bye` (unavailable).
- The class is KWin's `resourceClass`: the Wayland app ID, as on Hyprland. For X11 windows KWin
  lower-cases `WM_CLASS`, so an X11 app rule made on Hyprland with capitals won't match there.
- Calls not sent by `org.kde.KWin`'s current name holder are refused. Available from the script's
  first report; `org.kde.KWin` leaving the bus makes it unavailable, and its return reloads the
  script. Quit unloads it (a flushed no-reply call) and deletes the file.
- Plain ES5 with Plasma 5 fallbacks (`clientActivated`, `activeClient`, `screen`); only Plasma 6
  is tested. `tests/backend/kwin_nested.py` runs it in a headless `kwin_wayland --virtual` on a
  private bus with two GTK windows (manual, not in `check.sh`).

### 3.4.2 Focus source (GNOME Shell extension)
- Mutter tells clients nothing about other windows, so `data/gnome-shell/vibemapp@albertflindt.github.io`
  (ESM, GNOME 45+; only 51 is tested) runs inside GNOME Shell. meson installs it to
  `/usr/share/gnome-shell/extensions/`; GNOME Shell on Wayland only finds new extensions at login.
- It exports `/io/github/albertflindt/Vibemapp/Shell` (`io.github.albertflindt.Vibemapp.Shell`:
  `Hello()`, signal `Event(s json)`, `ApiVersion` = 1) on GNOME Shell's own connection and emits
  `events.py` events: `focus` on `notify::focus-window` (class `get_wm_class()`, X11 classes as
  is; `output` always `""`), `title` on the focused window's `notify::title`, `windows` (`get_tab_list`,
  most recent first, deferred to idle after focus, create and unmanage) and `bye` in `disable()`
  (also on screen lock).
- `backend/focus/gnome.py` subscribes to `Event` from `org.gnome.Shell` (signals from another
  sender are dropped) and calls `Hello()` whenever `org.gnome.Shell` appears, which re-sends the
  state. Without the extension `Hello` fails and the source stays unavailable; enabling it later
  sends the state by itself.
- **UI:** on GNOME the Smart Layers banner follows the extension's state from
  `org.gnome.Shell.Extensions` (`ui/gnome_extension.py`, live via `ExtensionStateChanged`): not
  found → log out and back in; disabled → an **Enable** button (`EnableExtension`); error/out of
  date → couldn't start; enabled without events → isn't responding.
- **No overlay on GNOME** (Mutter has no layer-shell): the Overlay page, the Trackpad page's
  on-screen settings and `--toggle-overlay` say it isn't supported on GNOME yet, instead of the
  install hint. With no tray host, Preferences names the
  AppIndicator extension.
- `tests/backend/gnome_nested.py` runs the extension in `gnome-shell --headless` on a private bus
  (GSettings in memory, own XDG dirs) with a test-only helper extension that leaves the overview
  and activates windows (manual, not in `check.sh`). From source, install the extension with
  `gnome-extensions install`, or symlink it into `~/.local/share/gnome-shell/extensions/`.

### 3.4.3 Focus source (niri)
- `backend/focus/niri.py` connects to `$NIRI_SOCKET`, or the newest live
  `$XDG_RUNTIME_DIR/niri.*.sock` (shells not started by niri may lack the variable), sends the one
  request `"EventStream"` and reads one JSON event per line after `{"Ok":"Handled"}`. The stream
  starts with the full state, so nothing is queried. Vibemapp never sends actions.
- Used events: `WindowsChanged`, `WindowOpenedOrChanged` (a focused window means no other is;
  title changes arrive here), `WindowClosed`, `WindowFocusChanged`, `WindowFocusTimestampChanged`,
  `WorkspacesChanged`, `WorkspaceActivated`. Focus is reported only after the first
  `WindowsChanged`, so start-up doesn't flash "nothing focused".
- Class = `app_id`, pid = `pid`, monitor = the output of the focused window's workspace (else of
  the focused workspace). The window list is most recently focused first: focus changes seen by
  Vibemapp first (niri updates `focus_timestamp` only after a window has kept focus a moment), then
  niri's timestamps.
- An `Err` reply or a closed socket makes it unavailable; it reconnects with backoff (niri restart).

### 3.4.4 Focus source (wlroots compositors)
- `backend/focus/wlr.py` opens its own Wayland connection with pywayland (`python-pywayland`, an
  optdepend) and binds `zwlr_foreign_toplevel_manager_v1` (up to v3) and every `wl_output` v4+
  (for its `name`, the connector). Sway, river, labwc and Wayfire offer it.
- Handle events (`title`, `app_id`, `state`, `output_enter`/`output_leave`) are applied on `done`.
  The focused window is the one whose `state` most recently gained `activated` (2). Its first
  output is the monitor. `closed` removes it. The window list is most recently focused first.
- No pid in the protocol, so Steam-game rules don't match here. No requests that change windows
  are sent. If the compositor ends the connection (or sends `finished`), the source becomes
  unavailable; Vibemapp's own window goes with the compositor anyway.
- The GLib main loop watches the connection's fd: `read()` → `dispatch(block=False)` → `flush()`.
- `_wlr_foreign_toplevel.py` is generated, with the `.wayland` imports changed to
  `pywayland.protocol.wayland`:
  `pywayland-scanner -i /usr/share/wayland/wayland.xml
  /usr/share/wlr-protocols/unstable/wlr-foreign-toplevel-management-unstable-v1.xml -o OUT`.
- **UI:** without python-pywayland on an unknown desktop, the Smart Layers banner names the package.
- `tests/backend/wayland_nested.py` runs headless Sway and labwc, and niri nested in a headless
  Sway (niri has no headless backend), each with two GTK windows (manual, not in `check.sh`).

### 3.5 Pointing device (Navigator)
`backend/pointer.py` (pure logic), read by `zsa_service.py`; contract: `PointerKind`,
`PointerActivity`, `get_pointer_kind()`, `pointer-changed`, `pointer-activity`, `pointer-tracking`.
- **Detection order:** the loaded layout's `navigators` (3.3) first: a trackpad there (or a touchpad
  interface) is TRACKPAD, else a trackball there is TRACKBALL right away, with its mouse interface
  read for activity; no Navigator there means no trackball. A trackpad on one half and a trackball
  on the other report TRACKPAD, and both send activity with their own kind. Before the layout loads,
  or when it doesn't say (an old cache offline), the hardware checks below decide. A layout that
  changes the answer emits `pointer-changed`.
- **Trackpad:** a touchpad sibling makes `get_pointer_kind()` TRACKPAD on connect. Its node is
  opened read-only (non-blocking fd, GLib io watch) only while `pointer-tracking` is on.
  Voyager reports (verified): id 1, 16 bytes; two finger slots (bit0 confidence, bit1 tip; contact
  id; X, Y u16 LE 0–2048), scan time, contact count (low nibble), buttons 1–3 (bits 4–6). ~125 Hz
  while touched, one tip=0 report per lift, then silence. Hybrid frames (count 0 = continuation)
  are handled. Fields are found by a small descriptor parser, not hard-coded offsets.
- **Inference** (`TrackpadInterpreter`): TOUCH on fingers down or a finger-count change (motion
  restarts there); MOVE (1 or 3+ fingers) / SCROLL (2 fingers, direction of the finger motion,
  dominant axis, 2:1 hysteresis) once the mean moves 1.5 mm (descriptor's physical size; Voyager
  ≈ 37 units/mm); IDLE after `POINTER_IDLE_MS` without motion, fingers still down; on lift TAP if
  ≤ 180 ms, no motion and no button (fingers = most during it), then IDLE with 0 fingers. No
  report for 0.5 s while touched counts as a lift (never a tap). CLICK/RELEASE from the buttons.
  While TOUCH/MOVE/SCROLL the same action is re-sent with fresh `contacts` (0..1 of the logical
  range) and accumulated `motion` at most every `POINTER_FRAME_MS`; a timer flushes the last one.
- **Trackball fallback** (layout doesn't say): without a touchpad, the mouse sibling is read whenever
  Oryx is paired. Mouse keys use it too, so it's a trackball only after motion for 150 ms with no
  Oryx key held and none
  within 200 ms (`TrackballDetector`). Then TRACKBALL, remembered in
  `$XDG_STATE_HOME/vibemapp/pointer.json` by `<model>:<layout id>`, so it's known on the next
  start. Its activity (`MouseInterpreter`: MOVE, SCROLL from wheel/AC Pan, CLICK/RELEASE, IDLE)
  is only emitted for a known trackball. Not verified: no trackball has been seen.
- Unplug or read errors close the node quietly; the device monitor handles the disconnect.
- **Privacy:** activity is never recorded or stored; only the trackball flag is.
- Mock (`VIBEMAPP_MOCK_POINTER=trackpad|trackball|none`): a looping script fed through the real
  interpreters while `pointer-tracking` is on. The mock layout lists it as its Navigator, on the
  half `VIBEMAPP_MOCK_POINTER_SIDE=right|left` names (default right).

## 4. Features

### 4.1 Live layout
A custom `KeyboardView` (GtkSnapshot) draws keys as rounded rects in libadwaita colours:
tap label centred, hold label small at the bottom, accent for pressed keys. The layer selector
follows `layer-changed` with a crossfade. Clicking a layer only changes the view (optionally
requests it on the keyboard). Per-key tooltips use `Gtk.Tooltip.set_tip_area()` so they
follow the pointer. Transparent keys are faint dashed caps with the dimmed fall-through
label and ▽. Key and layer wiring is shared with the overlay (`ui/view_binder.py`).

No keyboard: an `Adw.StatusPage` "Connect Your Keyboard", with a udev hint when a ZSA device
exists but can't be opened.

#### 4.1.1 Key tester
Test Keys (Layout page keyboard menu, `win.key-tester`, a toggle) swaps the layer row under the
board for a summary ("12 of 52 keys pressed", "1 key chatters", "All 52 keys work") with Reset and
Done. Pure logic in `ui/key_tester.py`, fed from the live `key-event` signal with the time each
event reaches the main loop (no contract change). Pressed keys get a success tint, keys never
pressed stay plain, and a key **chatters** when two presses come less than `CHATTER_MS` (50 ms)
apart: faster than a finger taps one key twice, so the switch bounced past the firmware's
debounce. Releases don't count. Tooltips say how often a key was pressed or the shortest chatter
gap. It works on any layer and stops when the layout goes away.

#### 4.1.2 Layout export
Export Layout (same menu, `win.export-layout` with `pdf`, `png` or `svg`) saves every layer
through a file dialog (`ui/layout_export.py`). An unshown `KeyboardView` draws each layer with a
fixed light palette (`PAPER`, no drop shadows), so a cheat sheet prints the same in dark mode.
The page is the layout title, then per layer its colour dot, name and board, as one GtkSnapshot
render node drawn with cairo: SVG and PNG (2× size) hold all layers stacked, a PDF (version
1.4) has a page per layer, sized to the content. The toast offers Open.

### 4.2 Smart Layers
- Rules per layout id in `$XDG_CONFIG_HOME/vibemapp/smart-layers.json`
  (`{"version":1,"layouts":{"<id>":{"fallback":0,"rules":[...]}}}`, atomic writes).
- `AppRule.match` (`RuleMatch`; a missing field means `APP`):
  - `APP`: exact window class, optional title regex (`re.search`).
  - `CLASS_PATTERN`: regex that must `re.fullmatch` the class.
  - `STEAM_GAME`: empty `app_class` means any Steam game; an app id means that game (still
    matched and editable, no longer creatable from the UI).
  - `WORKSPACE`, `KEYBOARD_LAYOUT` (3.1, `RuleMatch.is_desktop`): `app_class` is the exact name of
    the active workspace or the selected keyboard layout ("Danish"), whatever app has focus, also
    with none. Only where the focus source reports them (`desktop_rules_supported`: Hyprland);
    elsewhere the kinds aren't offered and such a rule's row says it's never used. Older versions
    skip these rules when reading the file (and drop them when saving).
- **On-screen activity per rule** (additive, 1.8; `show_pointer` 1.10): `show_hold_actions`,
  `show_held_modifiers` and `show_pointer` (missing = true). While the focused window matches an
  enabled rule with one off, that pill (4.3.1–4.3.3) doesn't show, e.g. no Ctrl in games via All
  Steam Games. Checked at key press (pointer report) from the focused window, also while Smart
  Layers itself is paused. Switches in the rule dialog's On-Screen Activity group, hidden
  without gtk4-layer-shell (the rule keeps its values).
- First enabled matching rule wins; no match → fallback layer (`None` = don't change, the
  default). Set-layer is only sent when the target differs from the keyboard's layer; focus
  flips are debounced ~50 ms.
- A title-only change (same class) sends a layer only when the matched target changes, so a
  shell setting its title per command doesn't undo a layer toggled by hand. Focusing another
  app, enabling, connecting and rule edits re-assert the target. A new workspace or keyboard
  layout counts like a title change. Until a focus is known only desktop rules are used.
- **Hold** (3.1, `hold_layer(index)`, `hold_layer(None)`, `get_layer_hold`, `layer-hold-changed`):
  switches to a layer and sends nothing else until released, also with Smart Layers off. Layer
  keys on the keyboard still work. `request_layer` moves the hold along. Release evaluates the
  rules; when they pick no layer and the keyboard is still on the held one, it goes to layer 0.
  Not saved: a disconnect or quit ends it. Set from the Smart Layers page's Hold Layer row, the
  tray, D-Bus and the command line (4.9).
- While any key is held, switching waits until the last key is released (10 s timeout in case
  a KEYUP is lost). Set-layer is `layer_move`, which would drop a held MO/LT layer, e.g. when
  Super+arrow on a held layer moves focus.
- Our own window (both app IDs) is ignored, so editing rules doesn't reset the layer.
- Paused when disabled or disconnected; re-evaluates on enable/connect. Restores layer 0 on
  quit, SIGTERM or disconnect if Smart Layers moved it. Firmware keys TOGGLE_SMART_LAYER and
  TRIGGER_SMART_LAYER toggle the feature and force a re-evaluation.
- **Rule files** (Smart Layers page menu: Import Rules…, Export Rules…): one layout's rule set
  as JSON, `{"format":"vibemapp-smart-layers-rules","version":1,"layout":"<title>",
  "fallback":0|null,"rules":[...]}` (`smart_layers.rules_to_file`). Import also takes a bare
  rule list or a `smart-layers.json` holding a single layout. Layers are by index; rules for a
  layer the layout doesn't have are skipped, not pinned. With rules already there it asks: Add
  (skips rules for the same window, places the rest like Add Rule) or Replace (rules and
  fallback, in the file's order). The toast counts imported and skipped rules and has Undo.
- **Notifications** (opt-in, `notify-layer-changes`, off by default): `ui/layer_notifier.py`
  listens to `rule-applied` and sends one notification with the fixed id `layer-changed`
  (each replaces the last), low priority. Title: the layer ("Layer 2 · Media"); body:
  "Switched for Firefox" (focused app or Steam game name) or "No rule for Firefox, using the
  fallback layer". Skipped when the layer doesn't actually change or our window is active.
  `notify-excluded-layers` (`ai`, default `[]`) lists layers that never notify, e.g. a mouse
  layer the firmware turns on when the trackpad is touched: switches to them are silent, and
  while one is active the target is compared with the last active layer that isn't excluded
  (tracked from `layer-changed`), so Base → Mouse → a rule for Base is silent but a rule for
  Code notifies. With no such layer known it notifies. The decision is the pure `layer_notice`.
- **Steam detection:** class `steam_app_<id>` (Proton) or `SteamAppId`/`SteamGameId` in
  `/proc/<pid>/environ` (native). The `steam` client is never a game. Names come from
  `appmanifest_<id>.acf` in every library in `libraryfolders.vdf`; Proton, runtimes and
  redistributables are filtered out.
- **UI:** master `Adw.SwitchRow`, focus status row ("Focused: kitty → Layer 1", Steam game
  names), rules list (layer combo, enable switch, remove), fallback combo, `Adw.Banner` when
  the focus source is unreachable (text per desktop, `smart_layers_page.banner_text`; GNOME in
  3.4.2). On a desktop with no focus source at all (`KeyboardService.focus_source_supported`,
  a `NullFocusWatcher`) the sidebar item is grayed out with that text as its tooltip, like the
  Trackpad item, and Add Rule and the tray's Smart Layers toggle are disabled. Clicking the focus status row (when rules are editable) opens the
  window's rule (`rules_model.rule_for_window`: the winning rule, else a disabled app rule for
  that exact class) or Add Rule on the details step prefilled with the window's class (a Steam
  game keeps its name and icon; Back leads to the rule kinds, e.g. All Steam Games). Add Rule offers **App** (running or installed apps), **All Steam
  Games**, **Workspace** (name, prefilled with the active one), **Keyboard Layout** (a list) and
  **Window Class Pattern** (live regex validation and "matches: …" preview). New specific rules go
  above catch-all rules, workspace and keyboard layout rules above all app rules.
  A **Hold Layer** combo (Off, then the layers) sits under the status row, which shows "Held on …".

### 4.3 Overlay
A see-through, click-through drawing of the active layer with live key presses. Code:
`ui/overlay.py` (surfaces, `OverlayController`), `ui/overlay_state.py` (pure logic, see its
docstring for sizing and half-spacing rules), `ui/overlay_page.py`/`.ui`.
- **Requires `gtk4-layer-shell`** (optional package, no fallback window). `vibemapp/_preload.py`
  loads the library before any Gtk import. Without it the page shows "Overlay Unavailable"
  with the install command (on GNOME, which has no layer-shell, why instead), the tray item is hidden and `--toggle-overlay` prints a hint.
- Surfaces: plain `Gtk.Window`s not attached to the application, layer OVERLAY (above
  fullscreen windows), keyboard mode NONE, namespace `vibemapp-overlay`, exclusive zone -1,
  empty input region. One surface for a joined board, two when the halves are spaced apart.
- **Hiding never unmaps.** On Hyprland, unmapping a layer surface recomputes keyboard focus and
  takes it from another app's focused panel (e.g. Noctalia's session menu opened on a held
  layer). A hidden surface fades to transparent and parks on the BACKGROUND layer (below all
  windows, so not over fullscreen ones); showing moves it back to OVERLAY. A hidden surface
  switches layers without the crossfade, so the old layer never flashes. Surfaces are still
  rebuilt when placement changes (monitor, size, anchor, spacing).
- **Visibility** (`overlay-mode`): Off, On Selected Layers (default; `overlay-layers`, none
  ticked by default), Always. Optional hide after N idle seconds. Fades in over `overlay-fade-ms` (default 200 ms, 0 = instant)
  and out in three quarters of that. Vibemapp animates the fade itself; the compositor's layer
  animations never apply, since the surface is never unmapped.
- **Appearance:** anchor (bottom, top and the four corners, 24 px margin); monitor (focused
  via Hyprland, or a fixed connector); size as % of the real keyboard (19.05 mm per key unit,
  default 80 %, 96 DPI fallback; never more than 40 % of the monitor's height, so a laptop
  screen isn't covered); half spacing 0–100 %; at-rest opacity (pressed keys are
  full strength); fade duration. Drawing: outlines and tap labels only, white with a dark halo, no hold labels
  or tooltips; a layer-name pill.
- **Control:** a Preview switch on the page (`app.overlay-preview`), a tray checkbox,
  `app.toggle-overlay` / `vibemapp --toggle-overlay` for a desktop shortcut (the page shows a
  Hyprland `hl.bind` snippet, a niri `binds` entry, or on Plasma and elsewhere the command and
  where to add it;
  `overlay_page.shortcut_hint`). Works on KWin's layer-shell too. Toggle remembers the last non-off mode in memory.
- **Trackpad or trackball** (`overlay-pointer`, off; switch on the Trackpad page and in
  Appearance, grayed out without a device): one pad per `Layout.navigators` entry (its kind, lit
  only by activity of that kind), on the surface of its half. When `navigators_known` is False (a
  layout cached before 1.10) the right half gets the known device; known and empty: none. The
  Navigator snaps onto a half's inner edge above the thumb cluster, so the pad (`PointerView`,
  overlay style) is 1.5 key units across, 0.3 beside the inner edge of the half's unrotated keys,
  its bottom 0.3 above the thumb cluster's top, moved up past any key of the other half or the other
  pad (joined board); a board without halves gets it beside that side's outer edge. The part's and
  board's bounds grow to fit (`overlay_state.pointer_pad_bounds`); the layer pill stays aligned
  with the keys. Live while the overlay is shown; it never shows the overlay by itself.
- Additive contract: `get_pressed_keys()`, `get_focused_monitor()`, `focused-monitor-changed`.

#### 4.3.1 Hold-action pill
A short on-screen key labelled `Ctrl+C` when a key's hold action fires, e.g. hold C = Ctrl+C. Code:
`ui/hold_actions.py` (pure detection), `ui/hold_pill.py` (surface, `HoldPillController`), set
up by the application next to the overlay; settings in the Overlay page's Hold Actions group.
- **Detection is inferred.** Oryx key events are raw matrix events sent before QMK decides tap
  or hold (`pre_process_record_oryx`). Oryx builds "hold for another key" as a tap dance, which
  resolves as a hold when the key is still down one tapping term after its press and no other
  key was pressed meanwhile; `HoldDetector` watches for exactly that. A press within a term of
  the same key's tap continues the dance and doesn't count. Term: the key's, else the
  layout's, else 200 ms. Only `hold_combo` keys count, so mod-taps (permissive hold makes them
  uncertain) and layer keys never show a pill. A transparent key uses the base layer's key.
- **Look:** an overlay key. A `KeyboardView` in overlay style shows one key labelled with the
  combo, one key unit tall, 1u wide for two characters and wider in quarter units for longer
  labels. It follows the overlay's Appearance settings (`OverlayController.pill_style`): key
  size from Size, Opacity as its strength, Monitor, and the anchor's top or bottom edge. Its
  fade is its own (`hold-pill-fade-ms`, default 200: in, and three quarters of it out; 0 = instant).
- **Surface:** one layer-shell surface like the overlay's (OVERLAY layer, keyboard mode NONE,
  exclusive zone -1, empty input region, never unmapped once shown; hidden it parks on
  BACKGROUND), namespace `vibemapp-hold-pill`, anchored to the overlay's top or bottom edge
  only, so it's centred. 10 % of the monitor height in from that edge, or 12 px past the
  overlay while that is shown (`OverlayController.edge_clearance`). A visible (or fading) pill
  never moves; a new placement waits until it's hidden, so a gesture's pill stays put when a
  firmware auto mouse layer brings the overlay up. Visible while the key stays down, then `hold-pill-linger-ms`
  (default 900, 0 = fade at once); another hold replaces the text. Shown also while the
  Vibemapp window is active.
- **Settings:** `hold-pill` (off by default), Stay Visible and Fade Duration, and
  `hold-pill-excluded` (`"layer:index"` ids; the Keys expander lists every key with a hold action,
  all on by default), in the Overlay page's Hold Actions group above Appearance. A Smart Layers
  rule can turn it off (4.2). Needs gtk4-layer-shell.

#### 4.3.2 Held-modifier pill
While modifiers are held, the hold-action pill's surface shows them and the last key pressed with
them: `Ctrl`, `Ctrl+Shift`, `Ctrl+Shift+T`. Code: `ui/held_modifiers.py` (pure tracking,
`ModifierTracker`), fed by `HoldPillController` (`ui/hold_pill.py`) next to the hold detector.
- **Which keys:** `KeyBinding.modifier` (a lone modifier keycode such as `KC_LCTL`, `KC_MEH`) counts
  from its press. `KeyBinding.hold_modifier` (a mod-tap, e.g. hold A = Ctrl, or QMK's `LCTL_T`)
  counts once it's still down one tapping term after its press (the key's, else the layout's, else
  200 ms), as QMK decides without permissive hold. Keys pressed within that term are sent with the
  modifier, so the last of them shows when it resolves; released in time, the mod-tap was a tap and
  its tap label is the key. Layer-only keys (`MO`, `TG`, …) add nothing; a transparent key uses the
  base layer's. Both fields are additive (1.8) and come from `oryx_api.modifier_names`.
- **Text:** modifiers in Ctrl, Shift, Alt, AltGr, Super order, then the last key; a new key replaces
  it. Shift alone never shows (typing capitals). Keys typed before the first modifier are forgotten.
- **Look and timing:** the hold pill's surface and style (4.3.1), with its own fade
  (`modifier-pill-fade-ms`, default 200). It stays while modifiers are held and fades
  `modifier-pill-linger-ms` (default 900, 0 = at once) after the last one is released. A hold
  action firing in between shows over it while its key is down, then the modifiers come back.
- **Settings:** `modifier-pill` (off by default), Stay Visible and Fade Duration, in the Overlay
  page's Held Modifiers group, below Hold Actions. A Smart Layers rule can turn it off (4.2).
  Needs gtk4-layer-shell.

#### 4.3.3 Pointer pill and the Trackpad page
The keyboard's trackpad or trackball (3.5), drawn live on the hold pill's surface. Code:
`ui/pointer_activity.py` (pure: `PadModel`, `PointerTracker`, labels, `want_pointer`),
`ui/pointer_view.py` (`PointerView`, the drawing), `ui/hold_pill.py`, `ui/pointer_page.py`/`.ui`.
- **Drawing** (`PointerView` + `PadModel`): a round trackpad with a dot per finger at its contact
  (the pad's square 0..1 range mapped onto the disc, clamped), a fading trail behind moving fingers
  (220 ms), a ripple where a tap was (450 ms), a press-in flash on a click (260 ms, held while a
  button is down). A trackball is a shaded ball whose surface marks roll with `motion`, with short
  streaks; buttons flash it. The frame clock runs only while something fades. Two looks: overlay
  style (light outline, dark halo, overlay Opacity at rest; the same light colour fills it at 12 %
  while touched and flashes 35 % on a click; pill and overlay) and neutral theme colours on the
  page (window foreground at set strengths on the card, like the key outlines). Never the accent.
- **Pill:** the pad, 1.5 key units across (overlay Size), after a key with the held modifiers when
  `modifier-pill` shows them ("Ctrl" + the pad: Ctrl+scroll is zoom). A key typed with them replaces
  the pad; a firing hold action shows over it, then it comes back. `pointer-pill-actions` (click,
  tap, scroll, move = motion or touch) choose what makes it appear; once up, every report updates the
  drawing. The surface is always the pad's height (a lone key is centred on it), and with a
  modifier key a spacer as wide mirrors it, so the pad never moves as modifiers come and go.
  A click or tap isn't replaced by motion within 500 ms or while a button is down (a drag).
  It stays until IDLE, the RELEASE of a click, or at once for a tap, then `pointer-pill-linger-ms`
  (600) and fades with `pointer-pill-fade-ms` (200); held modifiers then come back without the last
  key. The text ("Two-Finger Scroll ↓") is only the accessible label and the page's caption: taps
  name the fingers, not the button libinput makes of them (a compositor setting).
- **Tracking:** `pointer_tracking` is on while the pill setting is on, the overlay's pad is shown, or
  the page is mapped (`want_pointer` owners).
- **Page:** sidebar item titled Trackpad (`input-touchpad-symbolic`), Trackball
  (`input-mouse-symbolic`) or "Trackpad & Trackball" without a device, then insensitive with a
  tooltip; if the device goes away while the page is shown, the window goes to Layout. A live view (large
  `PointerView` and a one-line, ellipsized caption whose height never changes: a homogeneous stack
  with a hidden probe holding the arrows, which come from a taller fallback font), On-Screen
  Activity (switch, Show For expander, Stay Visible, Fade Duration), Overlay (`overlay-pointer`; its
  subtitle names the half from `Layout.navigators`). Without gtk4-layer-shell the live view stays;
  On-Screen Activity and Overlay are replaced by one group saying why (GNOME: not supported yet;
  elsewhere: the install command with a copy button). A Smart
  Layers rule can turn the pill off (4.2).

### 4.4 Heatmap
Opt-in (`heatmap-recording`, default off). Stores only per-(local day, layer, key index)
counts per layout in `$XDG_DATA_HOME/vibemapp/heatmap/<layout_id>.json`, flushed at most every
~30 s and on shutdown. File version 2 adds, beside the unchanged `days` totals, `app_days`
(the same counts per focused app: window class, or `steam:<app id>`) and `app_names` (Steam game
names). Version 1 files load as All Apps only. Window titles are never stored. Contract:
`heatmap_recording`, `get_key_counts(period, layer, app)`, `list_heatmap_apps(period)`
(`HeatmapApp`), `reset_key_counts()` (clears per-app data too), `key-counts-changed`,
`HeatmapPeriod` (Today / 7 days / All time).
UI: opt-in status page when off; when on, a heatmap keyboard (sequential ramp readable in
light and dark, counts on keys, legend), period toggle, layer filter, totals and top keys,
pause and reset (confirmation dialog), and an App filter (hidden while no app has counts).

**Presses per Day** (3.1, `widgets.DailyGroup`, also on Insights): a bar per day from
`get_daily_counts(days, layer, app)` (`DayCount`, oldest first, gaps as 0, ends today), with the
page's filters. Today and 7 Days show the last 7 days, All Time everything since the first press,
at least 7 and at most 90 days. The average leaves out days without presses. A week labels every
bar; longer spans the busiest one, and every day's count is in its tooltip. Hidden without presses.

#### 4.4.1 Key pairs, ergo score and the Insights page
- **Finger map:** `geometries.FINGERS[model]` (one `Finger` per Oryx index) and `HOME_KEYS[model]`
  for all four boards, from the usual column convention (outer two columns pinky, then ring,
  middle, the rest index; rotated thumb-cluster keys and the Planck's centre bottom row are
  thumbs). Home row is the 3rd row (Planck: 2nd); the thumb home is the thumb key nearest the
  index home key.
- **Key pairs:** a separate opt-in (`pair-recording`, default off; the service property
  `pair_recording` only records while `heatmap_recording` is on too). A pair is two presses less
  than `PAIR_WINDOW_S` = 1 s apart, by (layer, key index). The previous press is kept in memory
  only and dropped on idle gaps, focus or layout change, disconnect and when either opt-in
  toggles. Stored per day as `pairs` (all apps) and `app_pairs` in the same v2 heatmap file.
- **Score** (`backend/ergo.py`, pure; all tunables in `WEIGHTS`): finger load and hand split,
  finger overload above a per-finger capacity, hand imbalance, same-finger pair rate (target
  under 1%), reach cost (distance from the finger's home key / finger strength) and layer-switch
  rate. Each part becomes a penalty; `score` = 100 − Σ penalties, clamped to 0..100. Contract:
  `get_ergo_report(period, app)` → `ErgoReport` (None without a finger map).
- The mock's Voyager geometry is the real one (`geometries.py`) in a row-interleaved key order, so it maps through `MOCK_TO_ORYX` before scoring. Report
  keys (`worst_same_finger`, which carries the `finger`) use the service's own indices, so the mock maps
  them back.
- **Insights page** (sidebar, Ctrl+5): Finger Load (since 1.5.0) and Presses per Day (4.4), with its own Period toggle and
  App filter: a bar per finger with a capacity line (warning colour above it) and the hand split, from
  `ErgoReport.finger_load` and `left_share`. A Recording group holds the key-press opt-in. States: no
  layout, recording off with no data (opt-in status page), no finger map, no presses yet.
- **Not shown since 1.5.0:** same-finger pairs, reach, layer switches, the score and Alternative
  Layouts. The backend still computes them (`ErgoReport`, `get_layout_comparisons`) so the contract
  stays additive. `pair-recording` has no switch and the app no longer binds it, so the service
  keeps its default (off) and no pairs are recorded; the GSettings key and stored pairs stay.
- **Letters** (`backend/keykinds.py`, pure): a key is a letter when its tap resolves to one alphabetic
  character (incl. language variants and Æ Ø Å; home-row mods stay letters), from `KeyBinding.tap_code`
  (additive, filled by `oryx_api`), the label only as a fallback.
- **Alternative layouts** (`backend/layouts.py`, pure): single letters are never moved, so the
  letters are compared as whole layouts. The base layer's 30-key letter block is found by QWERTY letter
  keycodes (the `;` slot right of L, `, . /` right of M; none found → no comparison). QWERTY, Colemak,
  Colemak-DH, Workman and Dvorak (its `'` on the `/` slot) are simulated by moving the block's layer-0
  presses and pairs with their character, then scored with `ergo.report`. Non-ASCII letters (Æ on the
  `;` slot) stay put; a letter a layout wants there goes to that layout's `;` slot. Contract:
  `get_layout_comparisons(period, app)` → `list[LayoutComparison]`, best first; nothing below `COMPARISON_MIN_PRESSES` = 2,000 presses.
  No UI since 1.5.0 (it was an Alternative Layouts group on the Insights page).

### 4.5 Tray and background
Hyprland has no minimise, so with "Show in tray" on and a tray host present, closing the
window hides it to a StatusNotifierItem (`org.kde.StatusNotifierItem` + `com.canonical.dbusmenu`
over Gio D-Bus, no GTK). `--background` starts in the tray; without a tray, "Run in
background" keeps the app alive with `Gio.Application.hold`. Left click toggles the window.
Menu: status header (keyboard and layer) / Show|Hide Vibemapp / Smart Layers / Hold Layer (holds
the current layer, 4.2) / Show Overlay / Preferences / Quit, without mnemonics. Re-registers if the watcher restarts.

### 4.6 Preferences
`Adw.PreferencesDialog`: run in background, show in tray, notify on layer changes and a Silent Layers
expander (one switch per layer of the loaded layout, insensitive while notifications are off,
a hint row with no layout; writes `notify-excluded-layers`) (Smart Layers group), Smart Layers on startup, auto-connect. On Hyprland the Lua autostart hint
(`hl.on("hyprland.start", function () hl.exec_cmd("vibemapp --background") end)`); elsewhere
(Hyprland ignores XDG autostart) a **Start at Login** switch writes or removes the XDG autostart entry
`$XDG_CONFIG_HOME/autostart/io.github.albertflindt.Vibemapp.desktop` (`vibemapp --background`,
`ui/autostart.py`; `Hidden=true` counts as off).

### 4.7 Lighting
Sidebar page **Lighting** (`ui/lighting_page.py`, Ctrl+7) shows the RGB Matrix animations the
keyboard's firmware has, played on the layout, for the Voyager and Moonlander (other boards: "No
Lighting Preview"). It only previews: the Oryx protocol can neither read nor set the animation,
and nothing writes LEDs (3.2).
- **Effects** (`backend/lighting.py`, pure): the 49 effects of ZSA's `firmware25` in enum order
  (`rgb_matrix_effects.inc`, the MULTI variants after their single one), which is the order
  `RGB_MOD` steps through, wrapping to Solid Colour. Both boards' `keyboard.json` turn on every
  effect except Starlight Smooth; Solid Colour can't be turned off. Last comes Oryx Live Colours,
  the `zsa/oryx` module's custom effect (`rgb_matrix_kb.inc`; Oryx builds set
  `RGB_MATRIX_CUSTOM_KB`): it shows colours a host sends over the Oryx protocol, so it is dark in
  the preview. 50 in all.
- **What Oryx turned off:** the layout's `revision.config.disabledAnimations` (Oryx's camelCase
  names) → `Layout.disabled_animations` (additive, 2.1). Oryx's exported `config.h` has an
  `#undef ENABLE_RGB_MATRIX_<NAME>` per name; 16 names were matched that way
  (`Effect.oryx_verified`; e.g. `spinBandSat`/`spinBandHue` are Band Pinwheel Sat/Val, `pendulum`
  is Hue Pendulum). The rest follow the same pattern but are guesses, so a name matching no effect
  is listed on the page ("Other Animations Turned Off").
- **Renderer:** each effect's maths ported from `animations/*_anim.h` and `animations/runners/`
  with QMK's 8-bit helpers (`sin8`, `atan2_8`, `scale8` with `FASTLED_SCALE8_FIXED`,
  `hsv_to_rgb`), on the boards' LED tables (`rgb_matrix.layout`: matrix position, `x`/`y`,
  flags; the Moonlander's LEDs run by column, and its centre is `(120, 36)`, the Voyager's QMK's
  `(112, 32)`). Firmware frames are simulated every 26 ms (`RGB_MATRIX_LED_FLUSH_LIMIT`); random
  triggers count how often their `scale16by8(timer, …) % n == 0` came true since the last frame.
  The C types are kept where they show: `sqrt16` takes 16 bits (the Moonlander's far corners
  wrap), a splash's `uint16_t tick - dist` wraps so LEDs the ring hasn't reached stay dark, and
  the typing heatmap cools one step a frame once 25 ms passed. Digital Rain counts task ticks,
  estimated at 3 ms. Brightness is always full; the Speed, Colour
  (hue) and Saturation sliders set the preview (defaults: QMK's 127, 0 and 255).
- **Key presses:** live `key-event` presses (while the page is visible) and clicks on the
  preview feed the reactive effects and the typing heatmap (8 remembered hits, as the firmware).
- **Layer colours:** an Oryx build's keymap paints each layer that has key colours over the
  animation (`set_layer_color`: the coloured keys, every other key off) unless
  `TOGGLE_LAYER_COLOR` turned it off. The page lists those layers (any key with `KeyBinding.color`);
  clicking one shows its colours on the preview until an animation is picked.
- **Page:** the preview (stays put, at most 36 % of the page height, keys 22–64 px) with the
  effect's name and "Animation n of m" in the cycle; lit keys keep their cap colour with the LED's
  hue as a glow around them and a tint that is stronger at the bottom edge. Below, in this order:
  Preview sliders; Layer Colours; Lighting Keys, every key on any layer whose tap code changes the
  lights (`RGB_*`, `RM_*`, `TOGGLE_LAYER_COLOR`, `LED_LEVEL`) with what it does and its layer
  (clicking one flashes it); and last, because it is long, the Animations list (cycle number,
  turned-off ones dimmed with "Turned off in Oryx", click to preview; the default is Cycle Left
  Right, QMK's default mode).

#### 4.7.1 Follow Keyboard
The firmware never reports its mode, hue, saturation or speed, so **Follow Keyboard** (a switch in
the Preview group) estimates them: `ui/lighting_tracker.py` `LightingTracker`, one per app
(`Application.lighting_tracker`), so presses count while the window is closed.
- **Calibration:** the user says once what the keyboard shows. Turning the switch on starts from
  the preview (the shown animation, if Oryx left it on, and the sliders). While following, clicking
  an animation that is on, or moving a slider, sets that part of the estimate; a turned-off
  animation is only previewed.
- **Counting:** every `key-event` press is looked up on the active layer (transparent keys fall
  through to the base layer, as `layer_move` does). A key whose tap code changes the lights steps
  the estimate the way `process_rgb.c` does (`lighting.step_state`): Next/Previous Animation move
  through the enabled effects and wrap (only once the mode is known), hue steps 8 and wraps,
  saturation and speed step 16 and stop at 0/255, Shift held on a plain Shift key reverses every
  step, `RGB_TOG` turns the lights off and on, Solid Colour jumps to mode 1, `TOGGLE_LAYER_COLOR`
  turns layer colours off and on. A key with a hold action counts on release when held shorter
  than its tapping term. A press whose layer change came after it counts on release.
  Brightness keys aren't tracked (the preview is always at full brightness).
- **What the page shows while following:** "Lights Off" with every key dark; else the active
  layer's colours if it has some and layer colours are on; else the estimated animation with
  "Estimated from key presses · Animation n of m". Without a known mode the caption asks the user
  to pick it.
- **Stored** per Oryx layout id in `$XDG_STATE_HOME/vibemapp/lighting.json`
  (`{"version": 1, "following": bool, "keyboards": {id: {mode, hue, sat, speed, on,
  layer_colors}}}`), written atomically; `VIBEMAPP_MEMORY_SETTINGS=1` keeps it in memory.
- **Drift:** presses the keyboard saw while Vibemapp wasn't running or paired, a reflash (EEPROM
  reset), Oryx changing the enabled effects, or a mod-tap Shift make the estimate wrong. The fix
  is to pick what the keyboard shows again.

#### 4.7.2 Find the Animation
A dialog (`ui/find_animation_dialog.py`, from the Preview group's "Find the Animation" row) for
telling which animation the keyboard shows when there are dozens enabled.
- **Traits** (`backend/lighting_finder.py` `TRAITS`, one per effect): `rest` (still, moving, or
  off while nobody types), `reacts` (key presses change it), `colours` (one hue in shades, or
  several at once), `pattern` for moving ones (whole keyboard, waves, from the middle, pinwheel,
  at random) and `reaction` for reacting ones (only the key, a cross, a spreading ring). A test
  renders every effect on both boards and checks `rest`, `reacts` and `colours` against the
  renderer (hue spread ≥ 0.15 in a frame is several); `pattern` and `reaction` are read from
  each effect's formula.
- **Questions** in `QUESTIONS` order; one is asked only when its answers split the enabled
  candidates (Oryx's turned-off ones are left out), each answer says how many it keeps, and
  "Not Sure" skips it. Answering truthfully leaves at most `SHOW_AT` (6) for every effect.
- **Results:** at 6 or fewer the candidates play side by side on the layout (unlabelled keys,
  the page's hue, saturation and speed, a random key pressed every 0.9 s for the reactive ones)
  with their cycle number and "This One". With no question left and more than 12, they're a list.
- **Choosing** sets the Follow Keyboard estimate to that animation (plus the sliders), turns
  following on and shows it.

### 4.9 D-Bus and command line
For status bars, scripts and compositor binds. Additive only: people's configs depend on the names.
- **D-Bus** (`layer_bus.py`): interface `io.github.albertflindt.Vibemapp.Layers` on the app's own
  session-bus name and object path (`/io/github/albertflindt/Vibemapp`; dev runs `…/Devel`).
  Exported in `do_dbus_register`, so it's there as soon as the name is.
  - Methods: `SetLayer(i)`, `CycleLayer(i step)` (wraps around), `HoldLayer(i)`, `ReleaseLayer()`.
    Errors: `….Layers.Error.NoKeyboard` and `….Error.InvalidLayer`.
  - Properties, with `PropertiesChanged` (only what changed): `Keyboard`, `Layer`, `LayerName`,
    `LayerColor`, `LayerNames`, `HeldLayer`. No keyboard: `Layer` is -1; no hold: `HeldLayer` is -1.
- **Command line** (`cli.py`), handled in the entry points before GTK is imported and without
  starting the app: `--layer` (print; `--json`, `--watch`), `--layer N|next|prev`,
  `--hold-layer [N]`, `--toggle-hold [N]`, `--release-layer`. Exit status 1 when Vibemapp isn't
  running, no keyboard is connected or the layer doesn't exist, 2 for wrong arguments.
  - Text output is `2 Media`; JSON is Waybar's custom-module format (`text`, `alt`, `tooltip`,
    `class`: `layer-N`, `held`, `disconnected`) plus `layer`, `held` and `color`.
  - `--watch` prints a line per change and outlives the app: an empty line (JSON: empty `text`)
    while there's no app or keyboard.
  - Output and messages aren't translated, as scripts read them. `VIBEMAPP_DEVEL=1` talks to the dev run.
- Setting a layer without holding it lasts until Smart Layers next switches.

## 5. Rename and migration
Formerly KeyMapp for Linux. On first start, `~/.config/keymappforlinux/` and
`~/.cache/keymappforlinux/` move to the `vibemapp` dirs (only missing entries if the new dirs
exist), and GSettings values are copied once from `/io/github/albertflindt/KeyMappForLinux/`
(guarded by `migrated-from-keymappforlinux`). Obsolete keys are reset once
(`obsolete-keys-version`). Both read old paths through a relocatable schema copy compiled to a
temp dir, because opening a fixed-path schema at another path aborts GIO.

## 6. Packaging
- `meson.build` installs the package to `$datadir/vibemapp/`, the `vibemapp` launcher, desktop
  file, metainfo, icons, the compiled gschema, the `.mo` translations and
  `/usr/lib/udev/rules.d/50-zsa.rules`.
- `packaging/arch/PKGBUILD` builds the `v$pkgver` tag from GitHub:
  `depends=(python python-gobject python-cairo gtk4 libadwaita glib2 pango graphene
  hicolor-icon-theme)` (Pango and Graphene are imported directly, so they're listed though GTK
  pulls them in), `makedepends=(meson git gettext)`, `checkdepends=(xorg-server-xvfb)`, optdepends the
  focus sources (`hyprland`, `kwin`, `gnome-shell`, `niri`, `python-pywayland`) and
  `gtk4-layer-shell`. `conflicts=(keymappforlinux)`, no `replaces`: the old
  name was never in a repository or on the AUR, so pacman offers to remove it on install. Its
  `check()` runs the test suite on Xvfb (X11 even in a Wayland session), in a private session bus
  with memory GSettings, so a build in a clean chroot works and one on a desktop never touches it.
  The repo copy has `sha256sums=('SKIP')` because CI only creates the tag after the release PR is
  merged. `vibemapp.install` tells the user to replug the keyboard (pacman's udev hook reloads the
  rules, but a plugged-in device keeps its old permissions) and how to autostart it.
- `packaging/arch/aur-publish.sh` publishes it to the AUR: it clones
  `https://aur.archlinux.org/vibemapp.git` anonymously (push URL `ssh://aur@aur.archlinux.org/...`)
  into `packaging/arch/aur/` (git-ignored) or `$AUR_DIR`, copies the PKGBUILD and
  `vibemapp.install`, pins the tag's git checksum with `updpkgsums`, writes `.SRCINFO`, runs
  `namcap` if installed and commits. It pushes only with `--push`. Only stable tags go to the AUR.
  `AUR_DIR=<scratch dir>` without `--push` is a full rehearsal that needs no AUR account.
