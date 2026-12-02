# Roadmap

Each milestone is a major version. Its items land as minor releases on the way; the major
release comes when the milestone is done. Order within a milestone is a suggestion. What's being
worked on right now is under "Next steps" in `PROGRESS.md`.

## 2.0: Ready for other people
Goal: someone with a ZSA keyboard and Hyprland can install it, and tells us what's missing.
- [ ] On the AUR. Sign-up is closed since the June 2026 malware incident (no request route), so
      ask aur-general for an existing maintainer to upload `vibemapp` and hand it over once it
      reopens (worked for others in Nov 2026). First, per the submission guidelines: a 0BSD
      `LICENSE` for the package sources and an obfuscated e-mail in the `# Maintainer:` line.
- [ ] Everything under "Not verified" in `PROGRESS.md` that a Voyager can check is checked.
- [ ] Bug report, feature request and "my desktop" issue forms, so feedback arrives in one shape.
- [ ] Announced where ZSA and Hyprland users are (ZSA's community, r/ErgoMechKeyboards,
      r/hyprland), asking which desktop and keyboard people use.

## 3.0: KDE Plasma
Goal: Smart Layers, overlay and pills on Plasma 6. Design, reasons and sources: `docs/desktops.md`.
- [ ] Desktop detection; the focus source's state in the contract, so the UI says what to do.
- [ ] Desktop-neutral texts; "Overlay Unavailable" tells a missing package from a desktop
      without layer-shell; an XDG autostart switch (Hyprland keeps its Lua snippet).
- [ ] Window-class matching across desktops decided (case, desktop id) and tested.
- [ ] One D-Bus focus receiver that desktop adapters push into; headless KWin and GNOME Shell
      test runs.
- [ ] KWin script loaded at runtime: focus, title and pid; then running apps, the output name
      and KWin restarts.
- [ ] Overlay and pills checked on KWin; an overlay shortcut (portal or desktop settings).
- [ ] Checked on Plasma with a Voyager: a Steam game, two monitors.

## 4.0: GNOME
Goal: as much of Vibemapp on GNOME as is worth its cost.
- [ ] First: decide per feature whether our own Shell extension earns its upkeep (without it,
      no Smart Layers; overlay and tray are missing either way).
- [ ] Extension spike in headless GNOME Shell, then extension v1 and its focus watcher.
- [ ] Onboarding: extension missing, disabled or waiting for a new login.
- [ ] No overlay and no tray handled: texts, hidden settings, what closing the window does.
- [ ] Packaging: the extension in the PKGBUILD, a `.Devel` desktop file.
- [ ] Checked on GNOME with a Voyager.

## 5.0: wlroots desktops
- [ ] Sway, niri, river, labwc, Wayfire: one wlr-foreign-toplevel backend (needs
      python-pywayland), or Sway and niri IPC if that's cheaper.

## Later
- [ ] Reconsider an AppImage for non-Arch users (see `docs/desktops.md`).
- [ ] GNOME extras through the extension: the overlay (window placement), a panel indicator.
- [ ] Moonlander, ErgoDox EZ and Planck EZ confirmed by people who own one.
- [ ] Translations: `po/` (`POTFILES`, `LINGUAS`) and meson `i18n.gettext('vibemapp')`. Strings
      are already in `_()`.
