"""gettext helper for backend user-visible strings (domain ``vibemapp``).

Kept separate from ``ui.i18n`` so the backend never imports UI modules.
"""

from __future__ import annotations

from ..i18n import DOMAIN, translation

_translation = translation()
_ = _translation.gettext

__all__ = ["_", "DOMAIN"]
