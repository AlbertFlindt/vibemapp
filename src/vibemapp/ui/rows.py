"""Rows with plain-text titles.

PyGObject doesn't set constructor properties in the order given, so
``Adw.ActionRow(title="a < b", use_markup=False)`` may parse the title as
markup before ``use-markup`` is off, and GTK warns. Set the text afterwards.
"""

from __future__ import annotations

from typing import TypeVar

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

R = TypeVar("R", bound=Adw.PreferencesRow)


def plain_text(row: R, title: str, subtitle: str | None = None) -> R:
    """Turn markup off, then set ``title`` (and ``subtitle``) as plain text."""
    row.set_use_markup(False)
    row.set_title(title)
    if subtitle is not None:
        row.set_subtitle(subtitle)
    return row
