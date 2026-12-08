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

if grep -R -n 'PRODUCT_BUNDLE_IDENTIFIER = "com.minh-ton.Reynard' "$SOURCE_ROOT/browser/Reynard.xcodeproj/project.pbxproj"; then
  echo "An upstream Reynard product bundle ID remains in project.pbxproj." >&2
  exit 1
fi

echo "Configured app bundle ID prefix: $NEW_PREFIX"
echo "The GeckoView framework bundle ID is intentionally unchanged."
