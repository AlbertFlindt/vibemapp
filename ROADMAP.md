# Roadmap

Each milestone is a major version. Its items land as minor releases on the way; the major
release comes when the milestone is done. Order within a milestone is a suggestion. What's being
worked on right now is under "Next steps" in `PROGRESS.md`.

## 2.0: More desktops
Goal: Smart Layers on the big desktops, not only Hyprland. `FocusWatcher` is the plug-in point;
the layout view works anywhere already.
- [ ] Everything under "Not verified" in `PROGRESS.md` that a Voyager can check is checked.
- [x] KDE Plasma: a KWin script that reports the active window over D-Bus (2.0 pre-release;
      check on hardware, see `PROGRESS.md`).
- [x] GNOME: a Shell extension for the focused window. Mutter has no layer-shell, so no
      overlay there; the UI says so. (Check on a real GNOME login, see `PROGRESS.md`.)
- [ ] Maybe niri: it has a focus event stream over IPC, so it's cheap.

## 3.0: Ready for other people
Goal: someone with a ZSA keyboard on Hyprland, Plasma or GNOME can install it, and tells us
what's missing.
- [ ] Published on the AUR (`packaging/arch/aur-publish.sh`), with the README's install section
      pointing there.
- [ ] Bug report, feature request and "my desktop" issue forms, so feedback arrives in one shape.
- [ ] Announced where ZSA and Linux desktop users are (ZSA's community, r/ErgoMechKeyboards,
      r/hyprland, r/kde, r/gnome), asking which desktop and keyboard people use.
- [ ] ErgoDox EZ and Planck EZ confirmed by people who own one.
- [ ] Sway, if the feedback asks for it.

## Later
- [ ] Translations: `po/` (`POTFILES`, `LINGUAS`) and meson `i18n.gettext('vibemapp')`. Strings
      are already in `_()`.
