#!/bin/bash
set -euo pipefail

OVERLAY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_ROOT="${1:-$OVERLAY_ROOT}"
OLD_PREFIX="com.minh-ton.Reynard"
NEW_PREFIX="com.r2"

files=(
  "browser/Reynard.xcodeproj/project.pbxproj"
  "tools/release/create-ipa.sh"
  "browser/Reynard/Entitlements/Reynard.private.entitlements"
  "browser/Helper/Entitlements/Reynard-Helper.private.entitlements"
  "browser/Reynard/Resources/Info.plist"
  "browser/Extensions/OpenIn/OpenInViewController.swift"
  ".github/source.json"
)

for relative_path in "${files[@]}"; do
  file="$SOURCE_ROOT/$relative_path"
  if [[ ! -f "$file" ]]; then
    echo "Required bundle-ID source file is missing: $relative_path" >&2
    exit 1
  fi
done

for relative_path in "${files[@]}"; do
  file="$SOURCE_ROOT/$relative_path"
  perl -0pi -e 's/\Qcom.minh-ton.Reynard\E/com.r2/g' "$file"
done

for relative_path in "${files[@]}"; do
  file="$SOURCE_ROOT/$relative_path"
  if grep -F -n "$OLD_PREFIX" "$file"; then
    echo "An upstream bundle-ID prefix remains in $relative_path." >&2
    exit 1
  fi
done

echo "Configured app bundle ID prefix: $NEW_PREFIX"
echo "The GeckoView framework bundle ID is intentionally unchanged."
