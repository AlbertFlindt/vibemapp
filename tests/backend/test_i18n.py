"""Translations: where they're found, and that every po/*.po is safe to use."""

from __future__ import annotations

import gettext
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibemapp import i18n

PO_DIR = Path(__file__).resolve().parents[2] / "po"
PLACEHOLDER = re.compile(r"\{[a-z_]*\}")
MNEMONIC = re.compile(r"_[^\W_]")


def languages() -> list[str]:
    text = (PO_DIR / "LINGUAS").read_text(encoding="utf-8")
    return [w for line in text.splitlines() if not line.startswith("#") for w in line.split()]


class LocaledirTest(unittest.TestCase):
    def test_explicit_dir_wins(self) -> None:
        env = {"VIBEMAPP_LOCALEDIR": "/src/build-dev/locale", "VIBEMAPP_PKGDATADIR": "/usr/share/vibemapp"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(i18n.localedir(), "/src/build-dev/locale")

    def test_installed_prefix(self) -> None:
        with mock.patch.dict(os.environ, {"VIBEMAPP_PKGDATADIR": "/opt/x/share/vibemapp/"}):
            os.environ.pop("VIBEMAPP_LOCALEDIR", None)
            self.assertEqual(i18n.localedir(), "/opt/x/share/locale")

    def test_system_default_from_source(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("VIBEMAPP_LOCALEDIR", None)
            os.environ.pop("VIBEMAPP_PKGDATADIR", None)
            self.assertIsNone(i18n.localedir())


@unittest.skipUnless(shutil.which("msgfmt"), "gettext's msgfmt isn't installed")
class CatalogTest(unittest.TestCase):
    """Compiles each po/<lang>.po the way meson does and reads it back."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.localedir = Path(cls._tmp.name)
        for lang in languages():
            out = cls.localedir / lang / "LC_MESSAGES" / f"{i18n.DOMAIN}.mo"
            out.parent.mkdir(parents=True)
            subprocess.run(["msgfmt", "--check", "-o", str(out), str(PO_DIR / f"{lang}.po")],
                           check=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def translation(self, lang: str) -> gettext.NullTranslations:
        with mock.patch.dict(os.environ, {"VIBEMAPP_LOCALEDIR": str(self.localedir),
                                          "LANGUAGE": lang}):
            return i18n.translation()

    def test_danish_is_used(self) -> None:
        da = self.translation("da")
        self.assertEqual(da.gettext("Preferences"), "Indstillinger")
        self.assertEqual(da.gettext("_Quit"), "_Afslut")
        self.assertEqual(da.ngettext("{n} animation", "{n} animations", 1), "{n} animation")
        self.assertEqual(da.ngettext("{n} animation", "{n} animations", 3), "{n} animationer")

    def test_unknown_language_falls_back_to_english(self) -> None:
        self.assertEqual(self.translation("xx").gettext("Preferences"), "Preferences")

    def test_placeholders_and_mnemonics_survive(self) -> None:
        """A lost ``{name}`` raises KeyError in .format(); a lost ``_`` loses the shortcut."""
        for lang in languages():
            catalog = self.translation(lang)._catalog   # type: ignore[attr-defined]
            for key, text in catalog.items():
                msgid = key[0] if isinstance(key, tuple) else key
                if not msgid:
                    continue   # the header
                with self.subTest(lang=lang, msgid=msgid):
                    self.assertEqual(sorted(PLACEHOLDER.findall(text)),
                                     sorted(PLACEHOLDER.findall(msgid)))
                    if MNEMONIC.search(msgid) and "{" not in msgid and "steam_app" not in msgid:
                        self.assertRegex(text, MNEMONIC)


if __name__ == "__main__":
    unittest.main()
