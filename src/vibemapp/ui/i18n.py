"""gettext for the UI (domain ``vibemapp``, set up in ``vibemapp.i18n``). No GTK imports."""

from __future__ import annotations

from ..i18n import DOMAIN, translation

_translation = translation()
_ = _translation.gettext
ngettext = _translation.ngettext

__all__ = ["_", "ngettext", "DOMAIN"]
