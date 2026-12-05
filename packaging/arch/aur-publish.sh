#!/usr/bin/env bash
# Publish the PKGBUILD to the AUR (https://aur.archlinux.org/packages/vibemapp).
# Run it after a stable release is out on GitHub. It copies PKGBUILD and vibemapp.install into
# a clone of the AUR repo (./aur, ignored by git), pins the tag's checksum, writes .SRCINFO and
# commits. Nothing is pushed without --push, which needs an AUR account with your SSH key.
# Needs pacman-contrib (updpkgsums); namcap is used when it's installed.
# AUR_DIR=/some/scratch/dir puts the clone elsewhere, for a rehearsal that leaves ./aur alone.
set -euo pipefail
cd "$(dirname "$0")"

push=0
[ "${1:-}" = "--push" ] && push=1

pkgver=$(sed -n 's/^pkgver=//p' PKGBUILD)
pkgrel=$(sed -n 's/^pkgrel=//p' PKGBUILD)
url=$(sed -n 's/^url="\(.*\)"$/\1/p' PKGBUILD)

if ! git ls-remote --exit-code --tags "$url.git" "refs/tags/v$pkgver" >/dev/null; then
  echo "Tag v$pkgver isn't on GitHub yet. Merge the release PR and wait for CI." >&2
  exit 1
fi
command -v updpkgsums >/dev/null || { echo "Install pacman-contrib (updpkgsums)." >&2; exit 1; }

aur=${AUR_DIR:-aur}
if [ ! -d "$aur/.git" ]; then
  # Cloning a package that doesn't exist yet gives an empty repo; the first push creates it.
  # Fetch anonymously over HTTPS, so a rehearsal needs no AUR account; push over SSH.
  git clone -q https://aur.archlinux.org/vibemapp.git "$aur"
  git -C "$aur" remote set-url --push origin ssh://aur@aur.archlinux.org/vibemapp.git
fi
git -C "$aur" pull -q --ff-only 2>/dev/null || true

cp PKGBUILD vibemapp.install "$aur/"
cd "$aur"
updpkgsums
makepkg --printsrcinfo > .SRCINFO
if command -v namcap >/dev/null; then
  namcap PKGBUILD
else
  echo "namcap isn't installed; skipping the lint."
fi

git add PKGBUILD vibemapp.install .SRCINFO
if git diff --cached --quiet; then
  echo "The AUR already has $pkgver-$pkgrel."
else
  git commit -q -m "Update to $pkgver-$pkgrel"
  git show --stat HEAD
fi

if [ "$push" = 1 ]; then
  git push origin HEAD:master
else
  echo "Not pushed. Check $PWD, then run: ${AUR_DIR:+AUR_DIR=$AUR_DIR }packaging/arch/aur-publish.sh --push"
fi
