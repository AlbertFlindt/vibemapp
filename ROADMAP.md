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
- [ ] Current layer over D-Bus and the command line (e.g. `vibemapp --layer`), so status bars
      (Waybar, Noctalia) can show it and scripts can react to it.
- [ ] Smart Layers rules by workspace and by keyboard layout (xkb), from Hyprland's events.

## Later
- [ ] Published on the AUR (`packaging/arch/aur-publish.sh`), with the README's install section
      pointing there. New AUR accounts can't be registered at the moment.
- [ ] More translations: Danish is done (2.1); add a language with `po/<lang>.po` and `po/LINGUAS`.
- [ ] COSMIC: its own protocol reports the focused window.
