#!/bin/bash
set -euo pipefail

OVERLAY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_ROOT="${1:-$OVERLAY_ROOT}"
PATCH_DIR="$OVERLAY_ROOT/overrides/app-patches"

if [[ ! -d "$PATCH_DIR" ]]; then
  echo "Missing app override directory: $PATCH_DIR" >&2
  exit 1
fi
if [[ ! -d "$SOURCE_ROOT/browser/Reynard" ]]; then
  echo "Expected an upstream Reynard source checkout at: $SOURCE_ROOT" >&2
  echo "Usage: $0 /path/to/reynard-browser" >&2
  exit 1
fi

shopt -s nullglob
patches=("$PATCH_DIR"/*.patch)

if (( ${#patches[@]} == 0 )); then
  echo "No app override patches found."
  exit 0
fi

cd "$SOURCE_ROOT"
for patch_file in "${patches[@]}"; do
  name="$(basename "$patch_file")"
  if git apply --reverse --check "$patch_file" >/dev/null 2>&1; then
    echo "Already applied: $name"
    continue
  fi
  git apply --check "$patch_file"
  git apply "$patch_file"
  echo "Applied: $name"
done
