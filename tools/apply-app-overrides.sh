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

  # This override is applied with exact, guarded source replacements. The
  # upstream file contains whitespace-only lines that have caused git-apply
  # context matching to fail even when the semantic source is unchanged.
  if [[ "$name" == "0003-lock-startup-ui-to-last-tab.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
replacements = [
    (
        "            return HomepageOpeningScreen.allCases.count",
        "            return 1",
    ),
    (
        "            guard HomepageOpeningScreen.allCases.indices.contains(indexPath.row) else {\n"
        "                return UITableViewCell()\n"
        "            }\n"
        "            \n"
        "            let openingScreen = HomepageOpeningScreen.allCases[indexPath.row]",
        "            let openingScreen = HomepageOpeningScreen.lastTab",
    ),
    (
        "            guard HomepageOpeningScreen.allCases.indices.contains(indexPath.row) else {\n"
        "                return\n"
        "            }\n"
        "            \n"
        "            Prefs.HomepageSettings.openingScreen = HomepageOpeningScreen.allCases[indexPath.row]\n"
        "            tableView.reloadSections(IndexSet(integer: indexPath.section), with: .none)",
        "            return",
    ),
]

already_applied = [
    "            return 1",
    "            let openingScreen = HomepageOpeningScreen.lastTab",
    "            return",
]
if all(item in source for item in already_applied) and "HomepageOpeningScreen.allCases.count" not in source:
    print("Already applied: 0003-lock-startup-ui-to-last-tab.patch")
    raise SystemExit(0)

for old, new in replacements:
    count = source.count(old)
    if count != 1:
        raise SystemExit(
            f"Homepage startup override refused: expected one exact source block, found {count}"
        )
    source = source.replace(old, new, 1)

path.write_text(source)
print("Applied: 0003-lock-startup-ui-to-last-tab.patch (guarded exact replacements)")
PY
    continue
  fi

  if git apply --reverse --check "$patch_file" >/dev/null 2>&1; then
    echo "Already applied: $name"
    continue
  fi
  git apply --check "$patch_file"
  git apply "$patch_file"
  echo "Applied: $name"
done
