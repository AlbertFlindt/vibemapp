"""Names of xkb keyboard layouts ("dk" -> "Danish"), from xkeyboard-config's list."""

from __future__ import annotations

import functools

RULES_LIST = "/usr/share/X11/xkb/rules/evdev.lst"


def parse_rules_list(text: str) -> dict[tuple[str, str], str]:
    """``{(layout, variant): name}`` from an ``evdev.lst``; variant "" is the layout itself."""
    names: dict[tuple[str, str], str] = {}
    section = ""
    for line in text.splitlines():
        if line.startswith("!"):
            section = line[1:].strip()
            continue
        code, _sep, name = line.strip().partition(" ")
        name = name.strip()
        if not name:
            continue
        if section == "layout":
            names[(code, "")] = name
        elif section == "variant":          # "  intl            us: English (US, intl., ...)"
            layout, sep, name = name.partition(": ")
            if sep:
                names[(layout, code)] = name
    return names


@functools.lru_cache(maxsize=1)
def _names() -> dict[tuple[str, str], str]:
    try:
        with open(RULES_LIST, encoding="utf-8") as f:
            return parse_rules_list(f.read())
    except OSError:
        return {}


def layout_names(layouts: str, variants: str = "",
                 names: dict[tuple[str, str], str] | None = None) -> list[str]:
    """Names for xkb's comma-separated ``layout`` and ``variant`` options, without unknown ones."""
    known = _names() if names is None else names
    codes = [c.strip() for c in layouts.split(",")]
    kinds = [v.strip() for v in variants.split(",")]
    kinds += [""] * (len(codes) - len(kinds))
    found = (known.get(pair) for pair in zip(codes, kinds))
    return list(dict.fromkeys(name for name in found if name))


__all__ = ["layout_names", "parse_rules_list"]
