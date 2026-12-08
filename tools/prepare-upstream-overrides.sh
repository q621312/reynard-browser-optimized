#!/bin/bash
set -euo pipefail

OVERLAY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"
PATCH_SOURCE="$OVERLAY_ROOT/overrides/patches"
PATCH_DEST="$SOURCE_ROOT/patches"

if [[ ! -d "$SOURCE_ROOT/engine/firefox" || ! -d "$PATCH_SOURCE" ]]; then
  echo "Expected an initialized upstream checkout and overlay patches." >&2
  exit 1
fi

mkdir -p "$PATCH_DEST"
cp -R "$PATCH_SOURCE/." "$PATCH_DEST/"
echo "Installed private Gecko patch overrides into $PATCH_DEST"
