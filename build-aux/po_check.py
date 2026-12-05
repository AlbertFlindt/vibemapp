#!/usr/bin/env python3
"""Keep the translations in step with the source (run by check.sh).

Checks that po/POTFILES lists every file with translatable strings (``_()``/``ngettext()`` in
Python, ``translatable="yes"`` in .ui files) and nothing that doesn't exist, that each language in
po/LINGUAS compiles with ``msgfmt --check``, and that po/vibemapp.pot holds the strings the source
has now. Untranslated or fuzzy strings are only reported.

``--update`` regenerates po/vibemapp.pot and merges it into every po/<lang>.po.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PO = ROOT / "po"
POT = PO / "vibemapp.pot"
# Data files with translatable strings; listed by hand because there are few of them.
DATA_FILES = [
    "data/io.github.albertflindt.Vibemapp.desktop",
    "data/io.github.albertflindt.Vibemapp.metainfo.xml",
    "data/io.github.albertflindt.Vibemapp.gschema.xml",
]
PY_MARK = re.compile(r"(?<![\w.`])(?:_|ngettext)\(")
UI_MARK = re.compile(r'translatable="yes"')
# The same keywords meson's i18n.gettext(preset: 'glib') passes, so both make the same .pot.
XGETTEXT_ARGS = ["--from-code=UTF-8", "--add-comments", "--keyword=_", "--keyword=N_",
                 "--keyword=C_:1c,2", "--keyword=NC_:1c,2", "--keyword=g_dngettext:2,3",
                 "--package-name=vibemapp", "--msgid-bugs-address=https://github.com/AlbertFlindt/vibemapp/issues"]


def needs_translation() -> set[str]:
    found = set()
    for path in sorted((ROOT / "src").rglob("*")):
        if path.suffix == ".py" and PY_MARK.search(path.read_text(encoding="utf-8")):
            found.add(str(path.relative_to(ROOT)))
        elif path.suffix == ".ui" and UI_MARK.search(path.read_text(encoding="utf-8")):
            found.add(str(path.relative_to(ROOT)))
    return found | set(DATA_FILES)


def potfiles() -> list[str]:
    lines = (PO / "POTFILES").read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def linguas() -> list[str]:
    text = (PO / "LINGUAS").read_text(encoding="utf-8")
    return [w for ln in text.splitlines() if not ln.startswith("#") for w in ln.split()]


def make_pot(out: Path) -> None:
    subprocess.run(["xgettext", *XGETTEXT_ARGS, "--directory", str(ROOT),
                    "--files-from", str(PO / "POTFILES"), "--output", str(out)], check=True)


def msgids(pot: Path) -> set[str]:
    """The (msgctxt, msgid, msgid_plural) entries of a .pot/.po, without its header."""
    out = subprocess.run(["msgcat", "--no-location", "--no-wrap", "--sort-output", str(pot)],
                         check=True, capture_output=True, text=True).stdout
    return {block for block in (b.split("\nmsgstr")[0] for b in out.split("\n\n"))
            if 'msgid ""' not in block.splitlines()[0:1] and "msgid " in block}


def main() -> int:
    errors = []
    listed = potfiles()
    for rel in listed:
        if not (ROOT / rel).is_file():
            errors.append(f"po/POTFILES lists {rel}, which doesn't exist")
    for rel in sorted(needs_translation() - set(listed)):
        errors.append(f"{rel} has translatable strings but isn't in po/POTFILES")
    for lang in linguas():
        if not (PO / f"{lang}.po").is_file():
            errors.append(f"po/LINGUAS lists {lang}, but po/{lang}.po doesn't exist")
    if errors:
        for e in errors:
            print(f"    {e}", file=sys.stderr)
        return 1

    if not shutil.which("xgettext"):
        print("    gettext not found, skipping the .pot and .po checks")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp) / "vibemapp.pot"
        make_pot(fresh)
        if "--update" in sys.argv:
            shutil.copy(fresh, POT)
            for lang in linguas():
                subprocess.run(["msgmerge", "--quiet", "--update", "--backup=none",
                                str(PO / f"{lang}.po"), str(POT)], check=True)
        elif not POT.is_file() or msgids(fresh) != msgids(POT):
            errors.append("po/vibemapp.pot is out of date: run build-aux/po_check.py --update, "
                          "then translate the new strings in po/*.po")
        for lang in linguas():
            po = PO / f"{lang}.po"
            run = subprocess.run(["msgfmt", "--check", "--statistics", "--output-file", "/dev/null",
                                  str(po)], capture_output=True, text=True)
            if run.returncode:
                errors.append(f"po/{lang}.po doesn't compile:\n{run.stderr}")
            else:
                print(f"    {lang}: {run.stderr.strip()}")
    for e in errors:
        print(f"    {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
