"""Where Vibemapp's translations live (gettext domain ``vibemapp``). No GTK imports.

``ui.i18n`` and ``backend._i18n`` build their ``_()`` on this. Importing it also binds the
domain for C-level gettext, which GtkBuilder uses for ``translatable="yes"`` in the ``.ui``
templates (``<interface domain="vibemapp">``).
"""

from __future__ import annotations

import gettext
import locale
import os

DOMAIN = "vibemapp"


def localedir() -> str | None:
    """``$VIBEMAPP_LOCALEDIR`` (``run-dev.sh``), else the installed prefix's ``share/locale``.

    ``None`` means the system default, which is right for a ``/usr`` install.
    """
    explicit = os.environ.get("VIBEMAPP_LOCALEDIR")
    if explicit:
        return explicit
    pkgdatadir = os.environ.get("VIBEMAPP_PKGDATADIR")
    if pkgdatadir:
        # $prefix/share/vibemapp -> $prefix/share/locale
        return os.path.join(os.path.dirname(pkgdatadir.rstrip("/")), "locale")
    return None


def translation() -> gettext.NullTranslations:
    return gettext.translation(DOMAIN, localedir=localedir(), fallback=True)


def _bind_c_domain() -> None:
    directory = localedir()
    if directory is None or not hasattr(locale, "bindtextdomain"):
        return
    try:
        locale.bindtextdomain(DOMAIN, directory)
    except OSError:   # pragma: no cover - only without a C gettext
        pass


_bind_c_domain()

__all__ = ["DOMAIN", "localedir", "translation"]
