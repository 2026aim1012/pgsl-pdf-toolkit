#!/usr/bin/env bash
# make_dmg.sh
# -----------
# Wraps the built Mac app in a .dmg: the familiar window where you drag the
# app onto the Applications folder.
#
# Build the app first, then run this from the project folder (on a Mac):
#     uv run pyinstaller pdf-toolkit.spec --noconfirm
#     bash packaging/macos/make_dmg.sh
#
# Result: PGSL-PDF-Toolkit-<version>-macOS.dmg in the project folder.
# GitHub's "Build apps" workflow runs this by itself.

set -euo pipefail

cd "$(dirname "$0")/../.."
APP="dist/PGSL PDF Toolkit.app"
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -n 1)
DMG="PGSL-PDF-Toolkit-${VERSION}-macOS.dmg"

if [ ! -d "$APP" ]; then
  echo "No app found at '$APP'. Build it first:"
  echo "    uv run pyinstaller pdf-toolkit.spec --noconfirm"
  exit 1
fi

# What the dmg window shows: the app and a shortcut to Applications.
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
ditto "$APP" "$STAGE/PGSL PDF Toolkit.app"   # ditto keeps the app intact
ln -s /Applications "$STAGE/Applications"

rm -f "$DMG"
hdiutil create \
  -volname "PGSL PDF Toolkit" \
  -srcfolder "$STAGE" \
  -fs HFS+ \
  -format UDZO \
  -ov \
  "$DMG" >/dev/null

echo "Made $DMG ($(du -h "$DMG" | cut -f1))"
