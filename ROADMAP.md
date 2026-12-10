# Roadmap

Each milestone is a major version. Its items land as minor releases on the way; the major
release comes when the milestone is done. Order within a milestone is a suggestion. What's being
worked on right now is under "Next steps" in `PROGRESS.md`.

## 3.0: Ready for other people
Goal: someone with a ZSA keyboard on Hyprland, Plasma, GNOME, niri or a wlroots compositor can
use it, and tells us what's missing.
- [x] Bug report, feature request and "my desktop" issue forms, so feedback arrives in one shape.
- [ ] niri: it has a focus event stream over IPC.
- [ ] wlroots compositors (Sway, river, labwc, Wayfire): one focus source over
      `wlr-foreign-toplevel-management`. Check first that a Wayland client library is a system package.
- [ ] Key tester on the Layout page: press every key, mark the ones never pressed and flag
      chatter (two presses very close together), from the live key events.
- [ ] Export the layout (all layers) as SVG, PNG or PDF from the Layout page, for a cheat sheet
      or a bug report.
- [ ] Import and export Smart Layers rules as a JSON file, to move or share a rule set.

## 4.0: Integration
Goal: the desktop and scripts can see and steer the layer, and Smart Layers reacts to more than the app.
- [ ] Current layer over D-Bus and the command line (e.g. `vibemapp --layer`), so status bars
      (Waybar, Noctalia) can show it and scripts can react to it.
- [ ] Set or cycle the layer from the host (D-Bus, `vibemapp --layer N`, a compositor bind), and
      hold a chosen layer so Smart Layers doesn't replace it until released.
- [ ] Smart Layers rules by the active workspace (e.g. workspace 3 → layer 2, whatever app has
      focus) and by the selected keyboard layout (switching xkb layouts, e.g. us ↔ dk), from
      Hyprland's events. Not a key combination.
- [ ] Heatmap and Insights over time: today, this week and all time, and presses per day.

## Later
- [ ] Published on the AUR (`packaging/arch/aur-publish.sh`), with the README's install section
      pointing there. New AUR accounts can't be registered at the moment.
- [ ] More translations: Danish is done (2.1); add a language with `po/<lang>.po` and `po/LINGUAS`.
- [ ] COSMIC: its own protocol reports the focused window.
- [ ] Undecided: lighting set by the host (Oryx Live Colours: colours per app or layer, or as
      notifications). RAM only, but it would lift the rule that nothing writes LEDs (SPEC 3.2).
