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

  # Session flush coalescing is applied with guarded exact replacements because
  # git-apply context matching is unreliable for this upstream file's whitespace.
  if [[ "$name" == "0004-coalesce-background-session-flush.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
gecko_path = root / "browser/GeckoView/Session/GeckoSession.swift"
manager_path = root / "browser/Reynard/Client/SessionManagement/SessionManager.swift"
gecko = gecko_path.read_text()
manager = manager_path.read_text()

gecko_replacements = [
    (
        "    public func setActive(_ active: Bool) {\n"
        '        dispatcher.dispatch(type: "GeckoView:SetActive", message: ["active": active])\n'
        "        if !active {\n"
        "            flushSessionState()\n"
        "        }\n"
        "    }",
        "    public func setActive(_ active: Bool, flushOnDeactivation: Bool = true) {\n"
        '        dispatcher.dispatch(type: "GeckoView:SetActive", message: ["active": active])\n'
        "        if !active && flushOnDeactivation {\n"
        "            flushSessionState()\n"
        "        }\n"
        "    }",
    ),
]
manager_replacements = [
    (
        "    private(set) var isApplicationActive = true\n",
        "    private(set) var isApplicationActive = true\n"
        "    private var didPersistSessionStateForBackground = false\n",
    ),
    (
        "            session.setActive(isForeground)",
        "            session.setActive(isForeground, flushOnDeactivation: isForeground || !didPersistSessionStateForBackground)",
    ),
    (
        "    func applicationWillResignActive() {\n"
        "        isApplicationActive = false\n"
        "        persistSessionState()\n"
        "    }",
        "    func applicationWillResignActive() {\n"
        "        isApplicationActive = false\n"
        "        didPersistSessionStateForBackground = false\n"
        "        persistSessionState()\n"
        "    }",
    ),
    (
        "    func applicationDidBecomeActive() {\n"
        "        isApplicationActive = true\n"
        "    }",
        "    func applicationDidBecomeActive() {\n"
        "        isApplicationActive = true\n"
        "        didPersistSessionStateForBackground = false\n"
        "    }",
    ),
    (
        "                tabStore.flushPendingWrites()",
        "                tabStore.flushPendingWrites()\n"
        "                didPersistSessionStateForBackground = true",
    ),
    (
        '            } catch {\n'
        '                NSLog("Failed to persist session state before suspension: %@", "\\(error)")',
        '            } catch {\n'
        "                didPersistSessionStateForBackground = false\n"
        '                NSLog("Failed to persist session state before suspension: %@", "\\(error)")',
    ),
]

def apply_guarded(source, replacements, label):
    for old, new in replacements:
        old_count = source.count(old)
        new_count = source.count(new)
        if old_count == 1:
            source = source.replace(old, new, 1)
        elif old_count == 0 and new_count == 1:
            continue
        else:
            raise SystemExit(
                f"{label} override refused: expected exactly one old block or one already-applied new block; "
                f"old={old_count}, new={new_count}"
            )
    return source

# Validate and transform both files in memory before writing either one.
gecko_new = apply_guarded(gecko, gecko_replacements, "GeckoSession")
manager_new = apply_guarded(manager, manager_replacements, "SessionManager")
gecko_path.write_text(gecko_new)
manager_path.write_text(manager_new)
print("Applied: 0004-coalesce-background-session-flush.patch (guarded exact replacements)")
PY
    continue
  fi

  # Favicon cache I/O reduction uses guarded exact replacements. The patch's
  # minimal unified-diff context is brittle against upstream whitespace changes.
  if [[ "$name" == "0007-favicon-store-io-reduction.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Stores/FaviconStore.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()

replacements = [
    (
        "    private static let expirationDays = 30\n",
        "    private static let expirationDays = 30\n"
        "    // Cache maintenance is opportunistic; avoid a full SQLite and image-directory\n"
        "    // sweep on ordinary favicon reads.\n"
        "    private static let pruneInterval: TimeInterval = 24 * 60 * 60\n",
        "prune interval",
    ),
    (
        "    private var activeRequests: [String: Task<UIImage?, Never>] = [:]\n",
        "    private var activeRequests: [String: Task<UIImage?, Never>] = [:]\n"
        "    private var lastPruneAt: Date?\n",
        "last prune timestamp",
    ),
    (
        "        _ = updateTimestampsLocked(scopeKey: association.scopeKey, imageKey: association.imageKey, now: now)\n",
        "",
        "read timestamp write",
    ),
    (
        "    private func pruneExpiredEntriesLocked(now: Date) {\n",
        "    private func pruneExpiredEntriesLocked(now: Date) {\n"
        "        guard lastPruneAt.map({ now.timeIntervalSince($0) >= Self.pruneInterval }) ?? true else {\n"
        "            return\n"
        "        }\n"
        "        lastPruneAt = now\n",
        "prune interval guard",
    ),
]

# Check the entire transformation before writing the source file.
for old, new, label in replacements:
    old_count = source.count(old)
    new_count = source.count(new) if new else 0
    if new and new_count == 1:
        continue
    if old_count == 1:
        source = source.replace(old, new, 1)
    elif old_count == 0 and not new:
        continue
    else:
        raise SystemExit(
            f"FaviconStore override refused at {label}: expected one source block "
            f"or one already-applied replacement; old={old_count}, new={new_count}"
        )

required = [
    "private static let pruneInterval: TimeInterval = 24 * 60 * 60",
    "private var lastPruneAt: Date?",
    "guard lastPruneAt.map({ now.timeIntervalSince($0) >= Self.pruneInterval }) ?? true else",
]
if not all(item in source for item in required):
    raise SystemExit("FaviconStore override incomplete; source was not written")

path.write_text(source)
print("Applied: 0007-favicon-store-io-reduction.patch (guarded exact replacements)")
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
