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

  if [[ "$name" == "0025-reduce-navigation-history-thumbnail-retention.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Stores/NavigationHistoryStore.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
old = "    private let keptEntriesPerSide = 5"
new = "    private let keptEntriesPerSide = 1"
if source.count(old) == 1:
    source = source.replace(old, new, 1)
elif source.count(new) == 1 and old not in source:
    print("Already applied: 0025-reduce-navigation-history-thumbnail-retention.patch")
    raise SystemExit(0)
else:
    raise SystemExit(
        "Navigation-history thumbnail retention override refused: expected exactly "
        f"one upstream value of 5 or one already-applied value of 1; old={source.count(old)}, new={source.count(new)}"
    )
path.write_text(source)
print("Applied: 0025-reduce-navigation-history-thumbnail-retention.patch")
PY
    continue
  fi


  if [[ "$name" == "0024-reduce-inactive-tab-retention-under-memory-pressure.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/TabManagement/TabManager.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
old = "    private let minimumActiveTabCount = 3"
new = "    private let minimumActiveTabCount = 1"
if source.count(old) == 1:
    source = source.replace(old, new, 1)
elif source.count(new) == 1 and old not in source:
    print("Already applied: 0024-reduce-inactive-tab-retention-under-memory-pressure.patch")
    raise SystemExit(0)
else:
    raise SystemExit(
        "Inactive-tab retention override refused: expected one upstream value of 3 "
        f"or one already-applied value of 1; old={source.count(old)}, new={source.count(new)}"
    )
path.write_text(source)
print("Applied: 0024-reduce-inactive-tab-retention-under-memory-pressure.patch")
PY
    continue
  fi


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

  # Third-party add-on address-bar hooks are disabled with guarded exact replacements.
  # The upstream file has whitespace-only lines that make the unified diff brittle.
  if [[ "$name" == "0012-disable-third-party-addon-addressbar-menu.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Interface/BrowserViewController+AddressBar.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
prepare = "        addonCoordinator.prepareMenuIcons()\n"
old_method = (
    "    func addressBarAddonItems(_ addressBar: AddressBar) -> [AddressBarMenu.AddonItem] {\n"
    "        addonCoordinator.currentSiteMenuItems().map { item in\n"
    "            AddressBarMenu.AddonItem(\n"
    "                menuItem: item,\n"
    "                image: addonCoordinator.menuIcon(for: item.addon)\n"
    "            )\n"
    "        }\n"
    "    }"
)
new_method = (
    "    func addressBarAddonItems(_ addressBar: AddressBar) -> [AddressBarMenu.AddonItem] {\n"
    "        return []\n"
    "    }"
)

prepare_count = source.count(prepare)
old_count = source.count(old_method)
new_count = source.count(new_method)
if prepare_count == 1:
    source = source.replace(prepare, "", 1)
elif prepare_count != 0:
    raise SystemExit(f"Address-bar icon preload: expected 1 occurrence or already removed, found {prepare_count}")

if old_count == 1:
    source = source.replace(old_method, new_method, 1)
elif old_count == 0 and new_count == 1:
    pass
else:
    raise SystemExit(
        "Address-bar add-on menu override refused: expected the exact upstream method "
        f"or one already-applied replacement; old={old_count}, new={new_count}"
    )

if "addonCoordinator.currentSiteMenuItems()" in source or "addonCoordinator.prepareMenuIcons()" in source:
    raise SystemExit("Address-bar add-on menu references remain; source was not written")

path.write_text(source)
print("Applied: 0012-disable-third-party-addon-addressbar-menu.patch (guarded exact replacements)")
PY
    continue
  fi

  # Third-party add-on import/export is not part of the supported iOS product.
  # Keep legacy archive parsing safe: extension JSON is recognized but ignored.
  if [[ "$name" == "0013-remove-third-party-addon-backup-paths.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
files = {
    "models": root / "browser/Reynard/Client/UserData/UserDataModels.swift",
    "importer": root / "browser/Reynard/Client/UserData/UserDataImporter.swift",
    "exporter": root / "browser/Reynard/Client/UserData/UserDataExporter.swift",
    "utils": root / "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ImportExportViewUtils.swift",
    "export_ui": root / "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ExportPreferencesViewController.swift",
    "summary": root / "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ImportDataSummary.swift",
}
sources = {key: path.read_text() for key, path in files.items()}

def replace_once(key, old, new, label):
    source = sources[key]
    old_count = source.count(old)
    if old_count == 1:
        sources[key] = source.replace(old, new, 1)
        return
    if old_count == 0 and new in source:
        return
    raise SystemExit(f"{label}: expected one exact upstream block or an already-applied replacement; found {old_count}")

# Shared data model: only bookmarks and browsing history remain exportable/importable.
replace_once("models", "    case history\n    case extensions", "    case history", "UserDataType cases")
replace_once("models", "        case .history:\n            return \"History.json\"\n        case .extensions:\n            return \"Extensions.json\"", "        case .history:\n            return \"History.json\"", "UserDataType filenames")
replace_once("models", "    case history(fileName: String, report: HistoryImportReport)\n    case extensions(fileName: String, report: AddonImportReport)", "    case history(fileName: String, report: HistoryImportReport)", "UserDataImportResult cases")
replace_once("models", "    case unsupportedSafariExtensions\n", "", "obsolete Safari extension error")
replace_once("models", "        case .unsupportedSafariExtensions:\n            return \"Safari extension information cannot be used to reinstall Firefox add-ons.\"\n", "", "obsolete Safari extension error description")
replace_once("models", "The file does not contain supported bookmarks, history, or add-on data.", "The file does not contain supported bookmarks or history data.", "unsupported-file message")
replace_once("models", "Choose bookmarks for HTML, history or add-ons for JSON, or a ZIP for multiple categories.", "Choose bookmarks for HTML, history for JSON, or a ZIP for both categories.", "export-selection message")

# Importer: legacy extension JSON is intentionally ignored, never installed.
replace_once("importer", "                case .extensions:\n                    let result = try await AddonImporter.importAddons(from: source.url)\n                    report.results.append(.extensions(fileName: source.name, report: result))\n                case .safariExtensions:\n                    report.results.append(.skipped(\n                        fileName: source.name,\n                        reason: UserDataError.unsupportedSafariExtensions.localizedDescription\n                    ))", "", "importer extension restore branches")
replace_once("importer", "                case .safariExtensions:\n                    report.results.append(.skipped(\n                        fileName: source.name,\n                        reason: UserDataError.unsupportedSafariExtensions.localizedDescription\n                    ))", "", "legacy Safari extension import branch")
replace_once("importer", "        case chromeHistory\n        case extensions\n        case safariExtensions", "        case chromeHistory", "importer format cases")
replace_once("importer", "            case .extensions, .safariExtensions:\n                return .extensions", "", "importer data type mapping")
replace_once("importer", "        case \"extensions\":\n            let data = try Data(contentsOf: url, options: .mappedIfSafe)\n            if let root = try JSONSerialization.jsonObject(with: data) as? [String: Any],\n               root[\"extensions\"] is [Any] {\n                return .safariExtensions\n            }\n            return .extensions", "        case \"extensions\":\n            throw UserDataError.unsupportedFile", "legacy extensions JSON detection")

# Exporter: no AddonExporter route and no add-on-only JSON export selection.
replace_once("exporter", '        case "json" where types == [.history] || types == [.extensions]:', '        case "json" where types == [.history]:', "JSON export selection")
replace_once("exporter", "            case .history:\n                count = try await SafariHistoryExporter.exportHistory(to: destination)\n            case .extensions:\n                count = try await AddonExporter.exportAddons(to: destination)", "            case .history:\n                count = try await SafariHistoryExporter.exportHistory(to: destination)", "exporter add-on route")

# Import/export presentation no longer exposes add-ons as a data category.
replace_once("utils", "        case .history:\n            return NSLocalizedString(\"History\", comment: \"\")\n        case .extensions:\n            return NSLocalizedString(\"Add-ons\", comment: \"\")", "        case .history:\n            return NSLocalizedString(\"History\", comment: \"\")", "data type title")
replace_once("utils", "        case .history:\n            return \"reynard.clock\"\n        case .extensions:\n            return \"reynard.puzzlepiece.extension\"", "        case .history:\n            return \"reynard.clock\"", "data type icon")
replace_once("utils", "        case .history:\n            return String.localizedStringWithFormat(NSLocalizedString(\"%d websites\", comment: \"Website count\"), count)\n        case .extensions:\n            return String.localizedStringWithFormat(NSLocalizedString(\"%d add-ons\", comment: \"Add-on count\"), count)", "        case .history:\n            return String.localizedStringWithFormat(NSLocalizedString(\"%d websites\", comment: \"Website count\"), count)", "data type count")
replace_once("export_ui", "                    case .history:\n                        self.counts[type] = await HistoryStore.shared.siteCount()\n                    case .extensions:\n                        self.counts[type] = try await AddonRuntime.shared.list().filter { !$0.isBuiltIn }.count", "                    case .history:\n                        self.counts[type] = await HistoryStore.shared.siteCount()", "export add-on count")
replace_once("export_ui", "Export your bookmarks, history, and other browser data to a file that can be imported into other browsers.", "Export your bookmarks and browsing history to a file that can be imported into other browsers.", "export introduction")
replace_once("summary", "        case .extensions(_, let report):\n            let imported = report.restoredAddonCount + report.partiallyRestoredAddonCount\n            if imported > 0 {\n                hasImportedData = true\n            }\n            \n            let skipped = Set(report.issues.map(\\.addonID)).count - report.partiallyRestoredAddonCount\n            counts[.extensions, default: Counts()].imported += imported\n            counts[.extensions, default: Counts()].skipped += skipped\n            if report.partiallyRestoredAddonCount > 0 {\n                hasUnrestoredAddonSettings = true\n            }\n", "", "import summary add-on result")
replace_once("summary", "    private var hasUnrestoredAddonSettings = false\n", "", "import summary add-on state")
replace_once("summary", "        if type == .extensions, hasUnrestoredAddonSettings {\n            subtitle += \"\\n\" + NSLocalizedString(\"Some add-on settings couldn’t be restored.\", comment: \"\")\n        }\n", "", "import summary add-on warning")

# Guard against a partially transformed or still reachable third-party backup path.
checks = {
    "models": ["case extensions", "AddonImportReport"],
    "importer": ["AddonImporter.importAddons", "case .extensions", "case .safariExtensions", "return .extensions"],
    "exporter": ["AddonExporter.exportAddons", "case .extensions", "types == [.extensions]"],
    "utils": ["case .extensions", "Add-ons"],
    "export_ui": ["AddonRuntime.shared.list", "case .extensions"],
    "summary": ["case .extensions", "hasUnrestoredAddonSettings", ".extensions"],
}
for key, needles in checks.items():
    for needle in needles:
        if needle in sources[key]:
            raise SystemExit(f"Third-party add-on backup reference remains in {files[key].name}: {needle}")

for key, path in files.items():
    path.write_text(sources[key])
print("Applied: 0013-remove-third-party-addon-backup-paths.patch (guarded exact replacements)")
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

  # The video-decoder UI patch depends on the screen-awake row added by 0001.
  # Apply it with guarded, idempotent replacements instead of a brittle unified diff.
  if [[ "$name" == "0008-video-decoder-setting.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
prefs_path = root / "browser/Reynard/Client/Preferences/BrowserPreferences.swift"
runtime_path = root / "browser/Reynard/Client/Preferences/RuntimePreferences.swift"
settings_path = root / "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift"

prefs = prefs_path.read_text()
runtime = runtime_path.read_text()
settings = settings_path.read_text()

def replace_or_already(source, old, new, marker, label):
    if marker in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one insertion anchor, found {count}")
    return source.replace(old, new, 1)

# BrowserPreferences: register an ON-by-default preference and expose its accessor.
prefs = replace_or_already(
    prefs,
    "import UIKit\n",
    "import UIKit\nimport GeckoView\n",
    "import GeckoView",
    "video decoder GeckoView import",
)
prefs = replace_or_already(
    prefs,
    "            // Experimental\n            \n            // Compatibility\n",
    "            // Experimental\n            \n"
    "            // Video decoding\n"
    '            key("VideoDecoderSettings", "forceHardware"): true,\n'
    "\n"
    "            // Compatibility\n",
    'key("VideoDecoderSettings", "forceHardware"): true',
    "video decoder default",
)
prefs = replace_or_already(
    prefs,
    "    // MARK: - Screen Awake\n",
    "    // MARK: - Video Decoding\n"
    "    struct VideoDecoderSettings {\n"
    "        static var forceHardware: Bool {\n"
    "            get {\n"
    '                prefs.bool(forSetting: "VideoDecoderSettings", key: "forceHardware")\n'
    "            }\n"
    "            set {\n"
    '                prefs.set(newValue, forSetting: "VideoDecoderSettings", key: "forceHardware")\n'
    "                GeckoRuntime.setDefaultPrefs([\n"
    '                    "media.apple.hardware-video-decoding.force": newValue\n'
    "                ])\n"
    "            }\n"
    "        }\n"
    "    }\n"
    "\n"
    "    // MARK: - Screen Awake\n",
    "struct VideoDecoderSettings",
    "video decoder preference accessor",
)

# Apply the initial preference before browser tabs/runtime consumers are created.
runtime = replace_or_already(
    runtime,
    "        isApplied = true\n",
    "        isApplied = true\n"
    "\n"
    "        // Apply the selected VideoToolbox policy before creating browser tabs.\n"
    "        GeckoRuntime.setDefaultPrefs([\n"
    '            "media.apple.hardware-video-decoding.force": Prefs.VideoDecoderSettings.forceHardware\n'
    "        ])\n",
    '"media.apple.hardware-video-decoding.force"',
    "runtime video decoder preference",
)

# Add the settings switch immediately after the existing screen-awake switch.
settings = replace_or_already(
    settings,
    "struct GeneralSettingsSection {\n",
    "private final class VideoDecoderSettingsCell: UITableViewCell {\n"
    "    private let hardwareSwitch = UISwitch()\n"
    "\n"
    "    override init(style: UITableViewCell.CellStyle, reuseIdentifier: String?) {\n"
    "        super.init(style: .default, reuseIdentifier: reuseIdentifier)\n"
    '        textLabel?.text = NSLocalizedString("Force Hardware Video Decoding", comment: "Requests Apple VideoToolbox hardware decoding.")\n'
    "        selectionStyle = .none\n"
    "        hardwareSwitch.isOn = Prefs.VideoDecoderSettings.forceHardware\n"
    "        hardwareSwitch.addTarget(self, action: #selector(hardwareSwitchChanged(_:)), for: .valueChanged)\n"
    "        accessoryView = hardwareSwitch\n"
    "    }\n"
    "\n"
    "    required init?(coder: NSCoder) {\n"
    '        fatalError("init(coder:) has not been implemented")\n'
    "    }\n"
    "\n"
    "    @objc private func hardwareSwitchChanged(_ sender: UISwitch) {\n"
    "        Prefs.VideoDecoderSettings.forceHardware = sender.isOn\n"
    "    }\n"
    "}\n"
    "\n"
    "struct GeneralSettingsSection {\n",
    "private final class VideoDecoderSettingsCell",
    "video decoder settings cell",
)
settings = replace_or_already(
    settings,
    "        case screenAwake\n",
    "        case screenAwake\n        case videoDecoding\n",
    "        case videoDecoding",
    "video decoder row enum",
)
settings = replace_or_already(
    settings,
    "        case .screenAwake:\n            return ScreenAwakeSettingsCell()\n",
    "        case .screenAwake:\n            return ScreenAwakeSettingsCell()\n"
    "        case .videoDecoding:\n            return VideoDecoderSettingsCell()\n",
    "return VideoDecoderSettingsCell()",
    "video decoder row cell",
)
settings = replace_or_already(
    settings,
    "        case .screenAwake:\n            return\n",
    "        case .screenAwake:\n            return\n"
    "        case .videoDecoding:\n            return\n",
    "        case .videoDecoding:\n            return\n"
    "        }\n"
    "        viewController.navigationController?.pushViewController(destination, animated: true)",
    "video decoder row selection",
)

# Only write after every anchor in all three files has been validated.
prefs_path.write_text(prefs)
runtime_path.write_text(runtime)
settings_path.write_text(settings)
print("Applied: 0008-video-decoder-setting.patch (guarded, idempotent source replacements)")
PY
    continue
  fi

  # Remove the inert external-response add-on hook; ordinary downloads remain handled by DownloadCoordinator.
  if [[ "$name" == "0016-remove-inert-external-xpi-hook.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Interface/Addons/AddonCoordinator.swift" "$SOURCE_ROOT/browser/Reynard/Client/Interface/BrowserViewController+TabManager.swift" <<'PY'
from pathlib import Path
import sys

coordinator_path = Path(sys.argv[1])
tab_path = Path(sys.argv[2])
coordinator = coordinator_path.read_text()
tab = tab_path.read_text()

start_marker = "    func handleExternalResponse(_ response: WebResponse) -> Bool {"
end_marker = "    // MARK: - Tab State"
if start_marker in coordinator:
    start = coordinator.index(start_marker)
    end = coordinator.index(end_marker, start)
    block = coordinator[start:end]
    inert_stub = "return false" in block and "AddonRuntime.shared.install" not in block
    legacy_xpi_handler = (
        "AddonRuntime.shared.install" in block
        and "packageFileURL" in block
        and "shouldInterceptAMOInstall" in block
    )
    if not (inert_stub or legacy_xpi_handler):
        raise SystemExit("External response hook did not match the known disabled or legacy XPI handler shape")
    coordinator = coordinator[:start] + coordinator[end:]
elif "handleExternalResponse" in coordinator:
    raise SystemExit("Unexpected external response hook reference remains")

import re
install_calls = [
    f"{index + 1}: {line.strip()}"
    for index, line in enumerate(coordinator.splitlines())
    if re.search(r"AddonRuntime\.shared\.install\s*\(", line)
]
if install_calls:
    raise SystemExit("Unexpected AddonRuntime install call remains in AddonCoordinator.swift: " + "; ".join(install_calls))

import re
pattern = r"        if addonCoordinator\.handleExternalResponse\(response\) \{\n            return\n        \}\n[ \t]*\n"
tab, removed = re.subn(pattern, "", tab, count=1)
if removed == 0 and "addonCoordinator.handleExternalResponse(response)" in tab:
    raise SystemExit("External response call site has an unexpected shape")
    
if "handleExternalResponse" in coordinator or "handleExternalResponse" in tab:
    raise SystemExit("Dead external-response add-on hook remains")

coordinator_path.write_text(coordinator)
tab_path.write_text(tab)
print("Applied: 0016-remove-inert-external-xpi-hook.patch (guarded exact removals)")
PY
    continue
  fi

  # Remove the now-unreachable AMO XPI URL detector after external XPI installation is disabled.
  if [[ "$name" == "0015-remove-dead-amo-xpi-detector.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Interface/Addons/AddonCoordinator.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
start_marker = "    private func shouldInterceptAMOInstall("
end_marker = "    // MARK: - Presentation"
if start_marker in source:
    start = source.index(start_marker)
    end = source.index(end_marker, start)
    block = source[start:end]
    if block.count("private func ") != 1 or "addons.mozilla.org" not in block or ".xpi" not in block:
        raise SystemExit("AMO XPI detector block did not match expected single-function shape")
    source = source[:start] + source[end:]
elif "shouldInterceptAMOInstall" in source:
    raise SystemExit("Unexpected AMO XPI detector reference remains")

if "shouldInterceptAMOInstall" in source or "addons.mozilla.org" in source:
    raise SystemExit("Dead AMO XPI detector references remain")
path.write_text(source)
print("Applied: 0015-remove-dead-amo-xpi-detector.patch (guarded exact removal)")
PY
    continue
  fi

  # Third-party add-on automatic update polling is unnecessary without user-installed add-ons.
  # Keep the update delegate implementation intact for built-in runtime compatibility.
  if [[ "$name" == "0014-disable-third-party-addon-auto-update-scan.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Interface/Addons/AddonCoordinator.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
old = "        updateCoordinator.start()\n"
if source.count(old) == 1:
    source = source.replace(old, "", 1)
elif source.count(old) == 0:
    pass
else:
    raise SystemExit(f"Automatic add-on update scan: expected one startup call, found {source.count(old)}")

if "updateCoordinator.start()" in source:
    raise SystemExit("Automatic third-party add-on update scan remains reachable at startup")

path.write_text(source)
print("Applied: 0014-disable-third-party-addon-auto-update-scan.patch (guarded exact replacement)")
PY
    continue
  fi

  # User-installed WebExtensions are unsupported on this iOS build. Do not start
  # the global extension event router or send extension-only active-tab updates.
  # Reader View remains independent: ReaderModeController owns its built-in
  # extension installation and per-session AddonPort message bridge.
  if [[ "$name" == "0017-disable-third-party-addon-runtime-router.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
browser_path = root / "browser/Reynard/Client/Interface/BrowserViewController.swift"
tab_path = root / "browser/Reynard/Client/Interface/BrowserViewController+TabManager.swift"
coordinator_path = root / "browser/Reynard/Client/Interface/Addons/AddonCoordinator.swift"

browser = browser_path.read_text()
tab = tab_path.read_text()
coordinator = coordinator_path.read_text()

startup = (
    "        Task { @MainActor [weak self] in\n"
    "            guard let self else {\n"
    "                return\n"
    "            }\n"
    "            \n"
    "            await self.addonCoordinator.start()\n"
    "            if let session = self.tabManager.selectedTab?.session {\n"
    "                session.setAddonTabActive(true)\n"
    "            }\n"
    "        }\n"
)
if startup in browser:
    browser = browser.replace(startup, "", 1)
elif "await self.addonCoordinator.start()" in browser or "session.setAddonTabActive(true)" in browser:
    raise SystemExit("Browser startup add-on runtime task has an unexpected shape")

for call in (
    "        addonCoordinator.handleTabSelectionChange(from: previousTab, to: tab)\n",
    "        addonCoordinator.handleSelectedTabSessionReplacement(from: previousSession, to: replacementSession)\n",
):
    if tab.count(call) == 1:
        tab = tab.replace(call, "", 1)
    elif tab.count(call) != 0:
        raise SystemExit(f"Unexpected duplicate add-on tab-state call: {call.strip()}")

# Remove the app-side global runtime bootstrap and third-party active-tab hooks.
start = "    // MARK: - Runtime Lifecycle\n"
end = "    // MARK: - Menu Actions\n"
if start in coordinator:
    a = coordinator.index(start)
    b = coordinator.index(end, a)
    coordinator = coordinator[:a] + coordinator[b:]
elif any(token in coordinator for token in (
    "AddonEventRouter.shared.start()",
    "AddonRuntime.shared.list()",
    "handleTabSelectionChange",
    "handleSelectedTabSessionReplacement",
    "setAddonTabActive",
)):
    raise SystemExit("Unexpected partial AddonCoordinator runtime lifecycle block")

for path, source in (
    (browser_path, browser),
    (tab_path, tab),
    (coordinator_path, coordinator),
):
    forbidden = (
        "AddonEventRouter.shared.start()",
        "AddonRuntime.shared.list()",
        "handleTabSelectionChange",
        "handleSelectedTabSessionReplacement",
        "setAddonTabActive",
    )
    for item in forbidden:
        if item in source:
            raise SystemExit(f"Third-party add-on runtime bootstrap remains in {path.name}: {item}")

# Reader View's own built-in extension bootstrap and port bridge must remain untouched.
reader = (root / "browser/Reynard/Client/SessionManagement/ReaderMode/ReaderModeController.swift").read_text()
for required in (
    'private static let extensionID = "readerview@mozac.org"',
    "AddonRuntime.shared.ensureBuiltIn(",
    "session.setAddonMessageDelegate(",
    "AddonPortDelegate",
):
    if required not in reader:
        raise SystemExit(f"Built-in Reader View bridge missing after runtime trim: {required}")

browser_path.write_text(browser)
tab_path.write_text(tab)
coordinator_path.write_text(coordinator)
print("Applied: 0017-disable-third-party-addon-runtime-router.patch; Reader View bridge preserved.")
PY
    continue
  fi

  # With user-installed add-ons unsupported, remove the now-unreachable app-side
  # coordinator/router and address-bar add-on menu. Reader View has a separate
  # built-in extension path in ReaderModeController and is deliberately retained.
  if [[ "$name" == "0018-remove-dead-addon-coordinator-and-menu.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import re
import sys

root = Path(sys.argv[1])

def edit(relative, transform):
    path = root / relative
    source = path.read_text()
    updated = transform(source)
    path.write_text(updated)

def remove_once(source, old, label):
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one exact match, found {count}")
    return source.replace(old, "", 1)

browser = "browser/Reynard/Client/Interface/BrowserViewController.swift"
def trim_browser(source):
    source = remove_once(
        source,
        """    lazy var addonCoordinator = AddonCoordinator(
        delegate: self,
        sessionManager: sessionManager,
        tabManager: tabManager
    )
""",
        "BrowserViewController AddonCoordinator property",
    )
    if "addonCoordinator" in source or "AddonCoordinator" in source:
        raise SystemExit("BrowserViewController still references AddonCoordinator")
    return source
edit(browser, trim_browser)

address_controller = "browser/Reynard/Client/Interface/BrowserViewController+AddressBar.swift"
def trim_address_controller(source):
    source = source.replace("        addonCoordinator.prepareMenuIcons()\n", "")
    source, count = re.subn(
        r"    func addressBarAddonItems\(_ addressBar: AddressBar\) -> \[AddressBarMenu\.AddonItem\] \{.*?(?=    func addressBarDidRequestFindInPage)",
        "",
        source,
        flags=re.S,
    )
    if count != 1:
        raise SystemExit(f"Address bar add-on delegate methods: expected one block, found {count}")
    if "addonCoordinator" in source or "AddonMenuItem" in source or "AddonItem" in source:
        raise SystemExit("Address-bar controller still references third-party add-on menu")
    return source
edit(address_controller, trim_address_controller)

address_bar = "browser/Reynard/Client/Interface/Chrome/AddressBar/AddressBar.swift"
def trim_address_bar(source):
    source = remove_once(source, "    func addressBarAddonItems(_ addressBar: AddressBar) -> [AddressBarMenu.AddonItem]\n", "AddressBar add-on items delegate")
    source = remove_once(source, "    func addressBar(_ addressBar: AddressBar, didSelectAddon item: AddonMenuItem)\n", "AddressBar add-on selection delegate")
    source = remove_once(source, "    private var addonsMenu: UIMenu?\n", "AddressBar add-ons menu property")
    source = source.replace(
        "    private var preserveAutocompleteAfterResign = false\n",
        "    private var preserveAutocompleteAfterResign = false\n    private var pageMenu: UIMenu?\n",
        1,
    )
    source = source.replace("addonsMenu = AddressBarMenu.makeMenu(", "pageMenu = AddressBarMenu.makeMenu(")
    source = remove_once(source, "            addonItems: delegate?.addressBarAddonItems(self) ?? [],\n", "AddressBar add-on menu items argument")
    source = remove_once(
        source,
        """            onAddonSelected: { [weak self] item in
                guard let self else { return }
                self.delegate?.addressBar(self, didSelectAddon: item)
            },
""",
        "AddressBar add-on selection closure",
    )
    source = source.replace("addonsMenu", "pageMenu")
    if "Addon" in source or "addon" in source:
        raise SystemExit("AddressBar still contains third-party add-on integration")
    return source
edit(address_bar, trim_address_bar)

menu = "browser/Reynard/Client/Interface/Chrome/AddressBar/AddressBarMenu.swift"
def trim_menu(source):
    source = remove_once(source, '        static let manageAddonsMenu = UIMenu.Identifier("com.minh-ton.Reynard.AddressBarMenu.ManageAddons")\n', "Add-ons menu identifier")
    source = remove_once(
        source,
        """    struct AddonItem {
        let menuItem: AddonMenuItem
        let image: UIImage?
    }
    
""",
        "AddressBarMenu AddonItem model",
    )
    source = remove_once(source, "        addonItems: [AddonItem],\n", "AddressBarMenu add-on items argument")
    source = remove_once(source, "        onAddonSelected: @escaping (AddonMenuItem) -> Void,\n", "AddressBarMenu add-on selection callback")
    source, count = re.subn(
        r"        let addonsChildren: \[UIMenuElement\].*?        var pageActions: \[UIMenuElement\] = \[.*?\n        \]\n",
        "        var pageActions: [UIMenuElement] = []\n",
        source,
        count=1,
        flags=re.S,
    )
    if count != 1:
        raise SystemExit(f"AddressBarMenu add-ons submenu block: expected one block, found {count}")
    if "Addon" in source or "addon" in source:
        raise SystemExit("AddressBarMenu still contains third-party add-on integration")
    return source
edit(menu, trim_menu)

# These files have no remaining callers after the address-bar and startup hooks are removed.
for relative in (
    "browser/Reynard/Client/Interface/Addons/AddonCoordinator.swift",
    "browser/Reynard/Client/Interface/Addons/AddonEventRouter.swift",
    "browser/Reynard/Client/Interface/Addons/AddonMenuItem.swift",
    "browser/Reynard/Client/Interface/BrowserViewController+Addons.swift",
):
    path = root / relative
    if path.exists():
        path.unlink()

for relative in (
    browser,
    address_controller,
    address_bar,
    menu,
):
    source = (root / relative).read_text()
    if "AddonCoordinator" in source or "AddonEventRouter" in source:
        raise SystemExit(f"Coordinator/router reference remains in {relative}")

# Built-in Reader View must continue to own its own installation and message bridge.
reader = (root / "browser/Reynard/Client/SessionManagement/ReaderMode/ReaderModeController.swift").read_text()
for required in (
    'private static let extensionID = "readerview@mozac.org"',
    "AddonRuntime.shared.ensureBuiltIn(",
    "session.setAddonMessageDelegate(",
    "AddonPortDelegate",
):
    if required not in reader:
        raise SystemExit(f"Built-in Reader View bridge missing: {required}")

# Normal browser downloads remain independent of the removed XPI interceptor.
tab = (root / "browser/Reynard/Client/Interface/BrowserViewController+TabManager.swift").read_text()
if "downloadsCoordinator.process(response, for: tab)" not in tab:
    raise SystemExit("Normal browser download handling disappeared during coordinator removal")

print("Removed dead third-party AddonCoordinator/router and address-bar add-on menu; Reader View and normal downloads remain.")
PY
    continue
  fi

  if [[ "$name" == "0019-remove-orphaned-addon-ui-and-data.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
files = (
    # Third-party add-on UI, permission prompts, popups, and update management.
    "browser/Reynard/Client/Interface/Addons/AddonErrorPresentation.swift",
    "browser/Reynard/Client/Interface/Addons/AddonIconLoader.swift",
    "browser/Reynard/Client/Interface/Addons/AddonPermissionPromptViewController.swift",
    "browser/Reynard/Client/Interface/Addons/AddonPermissionSupport.swift",
    "browser/Reynard/Client/Interface/Addons/AddonPopupViewController.swift",
    "browser/Reynard/Client/Interface/Addons/AddonUpdateCoordinator.swift",
    "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Addons/AddonsPreferencesViewController.swift",
    "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Addons/AddonDetails/AddonDetailsPreferencesViewController.swift",
    "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Addons/AddonInformation/AddonInformationPreferencesViewController.swift",
    "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Addons/AddonPermissions/AddonPermissionsPreferencesViewController.swift",
    # Add-on-only data import/export/catalog implementation.
    "browser/Reynard/Client/UserData/Addons/AddonCatalog.swift",
    "browser/Reynard/Client/UserData/Addons/AddonDataFile.swift",
    "browser/Reynard/Client/UserData/Addons/AddonDataModels.swift",
    "browser/Reynard/Client/UserData/Addons/AddonExporter.swift",
    "browser/Reynard/Client/UserData/Addons/AddonImporter.swift",
    "browser/Reynard/Client/UserData/Addons/AddonVersionOrder.swift",
    # Only referenced by the now-removed add-on icon loader.
    "browser/Reynard/Client/Utilities/SVGIconRenderer.swift",
)
for relative in files:
    path = root / relative
    if path.exists():
        path.unlink()

# Remove the final error-presentation dependency on the deleted add-on data model.
path = root / "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ImportExportViewUtils.swift"
source = path.read_text()
old = '''        case is AddonDataError:
            return NSLocalizedString("Your add-ons couldn’t be exported. Try again.", comment: "")
'''
if source.count(old) == 1:
    source = source.replace(old, "", 1)
elif old not in source and "AddonDataError" not in source:
    pass
else:
    raise SystemExit("Add-on export error branch: expected one exact match or an already-removed branch")
path.write_text(source)

print("Removed orphaned third-party add-on UI/data sources; retained Gecko AddonRuntime for built-in Reader View.")
PY
    continue
  fi

  # The browser is sideloaded through TrollStore; remove the built-in updater's
  # network fetch, version parsing, and IPA deletion side effect. Keep inert UI
  # properties so any remaining hidden update views compile without networking.
  if [[ "$name" == "0020-remove-browser-update-network-check.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Startup/BrowserUpdates.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
required_old = (
    "private static let sourceURL = \"https://github.com/minh-ton/reynard-browser/releases/download/0.0.1-a1/source.json\"",
    "private func fetchUpdates() {",
    "private static func isVersion(",
    "try? FileManager.default.removeItem(at: sideloadIPA)",
)
stub = """// Updates are managed externally for this TrollStore build. Keep the
// properties consumed by legacy UI code, but perform no network or file I/O.
import Foundation

final class BrowserUpdates {
    static let shared = BrowserUpdates()

    private(set) var hasUpdate = false
    private(set) var latestVersion = \"\"
    private(set) var sourceData: Data?
    var cachedReleaseNotes: NSAttributedString?

    private init() {}
}
"""
if all(token not in source for token in required_old) and "final class BrowserUpdates" in source and "private init() {}" in source:
    print("Already applied: 0020-remove-browser-update-network-check.patch")
    raise SystemExit(0)
if not all(token in source for token in required_old):
    raise SystemExit("BrowserUpdates source did not match the audited upstream network updater; refusing replacement")
path.write_text(stub)
print("Applied: 0020-remove-browser-update-network-check.patch (network updater replaced with inert compatibility stub)")
PY
    continue
  fi

  if [[ "$name" == "0021-remove-in-app-update-settings.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/SettingsViewController.swift" "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Updates/UpdatesSettingsSection.swift" "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Updates/UpdateReleaseNotesCell.swift" <<'PY'
from pathlib import Path
import re, sys

settings = Path(sys.argv[1])
source = settings.read_text()

def sub_once(pattern, replacement, label, flags=0):
    global source
    updated, count = re.subn(pattern, replacement, source, count=1, flags=flags)
    if count != 1:
        raise SystemExit(f"Expected exactly one {label} in SettingsViewController.swift; found {count}")
    source = updated

sub_once(r"        case updates\n", "", "updates section enum case")
sub_once(r"            case \.updates:\n                return SettingsSectionText\(headerTitle: NSLocalizedString\(\"Update Available\", comment: \"\"\)\)\n", "", "updates section title")
sub_once(r"    private let updatesSection = UpdatesSettingsSection\(\)\n", "", "updates section property")
sub_once(r"^    private var allowUpdate: Bool \{.*?^    \}[ \t]*\n", "", "allowUpdate computation", re.S | re.M)
sub_once(r"        if !BrowserUpdates\.shared\.hasUpdate \{\n            hiddenSections\.insert\(\.updates\)\n        \}[ \t]*\n", "", "update visibility filter")
sub_once(r"        case \.updates:\n            return updatesSection\.rowCount\(allowUpdate: allowUpdate\)\n", "", "updates row count")
sub_once(r"        case \.updates:\n            return updatesSection\.cell\(\n                at: indexPath\.row,\n                allowUpdate: allowUpdate,\n                tintColor: view\.tintColor\n            \)\n", "", "updates cell")
sub_once(r"        case \.updates:\n            updatesSection\.selectRow\(at: indexPath\.row, allowUpdate: allowUpdate, from: self\)\n", "", "updates selection")
sub_once(r"        case \.updates where !allowUpdate:\n            return updatesSection\.unsupportedUpdatesFooterView\(\)\n        case \.updates where updatesSection\.installedThroughTrollStore:\n            return updatesSection\.trollStoreFooterView\(\)\n", "", "updates footer cases")
sub_once(r"^    override func tableView\(_ tableView: UITableView, heightForRowAt indexPath: IndexPath\) -> CGFloat \{.*?^    \}[ \t]*\n", "", "updates row height override", re.S | re.M)

for forbidden in ("UpdatesSettingsSection", "UpdateReleaseNotesCell", "updatesSection", "allowUpdate", "BrowserUpdates.shared", ".updates"):
    if forbidden in source:
        raise SystemExit(f"Updater settings reference remains: {forbidden}")
settings.write_text(source)

for raw in sys.argv[2:]:
    path = Path(raw)
    if path.exists():
        path.unlink()
print("Removed in-app update settings/download UI and its two source files.")
PY
    continue
  fi

  if [[ "$name" == "0022-remove-homepage-update-recommendations-and-badges.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import re, sys

root = Path(sys.argv[1])

def edit(relative, operations):
    path = root / relative
    source = path.read_text()
    for pattern, replacement, label, flags in operations:
        updated, count = re.subn(pattern, replacement, source, count=1, flags=flags)
        if count != 1:
            raise SystemExit(f"Expected exactly one {label} in {relative}; found {count}")
        source = updated
    path.write_text(source)

# Remove the homepage update recommendation enum and its controller dispatch.
edit("browser/Reynard/Client/Interface/Homepage/Sections/HomepageSection.swift", [
    (r"^    case updateAvailable\n", "", "updateAvailable recommendation case", re.M),
])
edit("browser/Reynard/Client/Interface/Homepage/HomepageRootViewController.swift", [
    (r"^        case \.recommendation\(\.updateAvailable\):\n.*?^            return viewController\n[ \t]*\n", "", "update recommendation controller branch", re.M | re.S),
])
(root / "browser/Reynard/Client/Interface/Homepage/Sections/UpdateAvailable/UpdateAvailableViewController.swift").unlink(missing_ok=True)
(root / "browser/Reynard/Client/Startup/BrowserUpdates.swift").unlink(missing_ok=True)
(root / "browser/Reynard/Client/Interface/Homepage/Sections/Recommendations/DonationRecommendationViewController.swift").unlink(missing_ok=True)

# Remove the homepage preference switch, but retain general recommendations and wallpaper controls.
edit("browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift", [
    (r"^        case newUpdates\n", "", "new updates preference row", re.M),
    (r"^    private let newUpdatesSwitch = UISwitch\(\)\n", "", "new updates switch property", re.M),
    (r"^            case \.newUpdates:\n                cell\.textLabel\?\.text = NSLocalizedString\(\"New Updates\", comment: \"\"\)\n                cell\.accessoryView = newUpdatesSwitch\n", "", "new updates preference cell", re.M),
    (r"^        newUpdatesSwitch\.addTarget\(self, action: #selector\(newUpdatesSwitchDidChange\(_:\)\), for: \.valueChanged\)\n", "", "new updates switch target", re.M),
    (r"^        newUpdatesSwitch\.isOn = Prefs\.HomepageSettings\.showsNewUpdates\n", "", "new updates switch refresh", re.M),
    (r"^    @objc private func newUpdatesSwitchDidChange\(_ sender: UISwitch\) \{\n        Prefs\.HomepageSettings\.showsNewUpdates = sender\.isOn\n    \}[ \t]*\n", "", "new updates switch action", re.M),
])

# Delete the now-unreferenced persisted setting and its accessor.
edit("browser/Reynard/Client/Preferences/BrowserPreferences.swift", [
    (r"^            key\(\"HomepageSettings\", \"showsNewUpdates\"\): true,\n", "", "new updates default preference", re.M),
    (r"^        static var showsNewUpdates: Bool \{\n.*?^        \}\n[ \t]*\n", "", "new updates preference accessor", re.M | re.S),
])

# Remove update-only notification name.
edit("browser/Reynard/Client/Extensions/Notifications.swift", [
    (r"^    static let appUpdateAvailable = Notification\.Name\(\"Settings\.AppUpdateAvailable\"\)\n", "", "app update notification", re.M),
])

# Remove Library settings tab badge observer and its badge mutation.
edit("browser/Reynard/Client/Interface/Library/LibraryViewController.swift", [
    (r"^        observeAppUpdateBadge\(\)\n", "", "library update badge setup call", re.M),
    (r"^    private func observeAppUpdateBadge\(\) \{\n.*?^    \}\n[ \t]*\n", "", "library update badge observer", re.M | re.S),
    (r"^    @objc private func markSettingsUpdateAvailable\(\) \{\n.*?^    \}\n", "", "library settings badge callback", re.M | re.S),
])

# Remove BrowserViewController's update badge startup call, notification observer, and callback.
edit("browser/Reynard/Client/Interface/BrowserViewController.swift", [
    (r"^        applyUpdateMenuButtonBadge\(\)\n", "", "browser update badge startup call", re.M),
    (r"        NotificationCenter\.default\.addObserver\(\n            self,\n            selector: #selector\(applyUpdateMenuButtonBadge\),\n            name: \.appUpdateAvailable,\n            object: nil\n        \)\n", "", "browser update badge notification observer", 0),
    (r"^    @objc func applyUpdateMenuButtonBadge\(\) \{\n        browserChrome\.setMenuButtonIndicatesUpdate\(BrowserUpdates\.shared\.hasUpdate\)\n    \}\n[ \t]*\n", "", "browser update badge callback", re.M),
])

# Donation UI was already removed by 0005; 0022 only removes its orphaned source file.

# The toolbar badge API was only called by the removed update notification path.
for relative, pattern, label in (
    ("browser/Reynard/Client/Interface/Chrome/BrowserChrome.swift",
     r"^    func setMenuButtonIndicatesUpdate\(_ hasUpdate: Bool\) \{\n.*?^    \}\n[ \t]*\n", "browser chrome update badge method"),
    ("browser/Reynard/Client/Interface/Chrome/Toolbar/TopToolbar.swift",
     r"^    func setMenuButtonIndicatesUpdate\(_ hasUpdate: Bool\) \{\n.*?^    \}\n[ \t]*\n", "top toolbar update badge method"),
    ("browser/Reynard/Client/Interface/Chrome/Toolbar/BottomToolbar.swift",
     r"^    func setMenuButtonIndicatesUpdate\(_ hasUpdate: Bool\) \{\n.*?^    \}\n[ \t]*\n", "bottom toolbar update badge method"),
):
    edit(relative, [(pattern, "", label, re.M | re.S)])

# Remove the now-obsolete setting from the preference defaults/accessors.
for relative in (
    "browser/Reynard/Client/Interface/Homepage/Sections/UpdateAvailable/UpdateAvailableViewController.swift",
):
    if (root / relative).exists():
        raise SystemExit(f"Update recommendation source still exists: {relative}")

print("Removed homepage update card, preference toggle, update notification, library/browser badges, and toolbar badge methods.")
PY
    continue
  fi

  if [[ "$name" == "0023-remove-unused-remote-debugging-ui-and-prefs.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import re, sys

root = Path(sys.argv[1])

def edit(relative, operations):
    path = root / relative
    source = path.read_text()
    for pattern, replacement, label, flags in operations:
        updated, count = re.subn(pattern, replacement, source, count=1, flags=flags)
        if count != 1:
            raise SystemExit(f"Expected exactly one {label} in {relative}; found {count}")
        source = updated
    path.write_text(source)

edit("browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/AdvancedSettingsSection.swift", [
    (r"(?m)^\s*case developer\s*\n", "", "developer settings row", 0),
    (r"(?s)\s*case \.developer:\s*return SettingsViewUtils\.disclosureCell\(title: NSLocalizedString\(\"Developer\", comment: \"\"\)\)\s*", "\n", "developer settings cell", 0),
    (r"(?s)\s*case \.developer:\s*let destination = DeveloperPreferencesViewController\(\)\s*viewController\.navigationController\?\.pushViewController\(destination, animated: true\)\s*", "\n", "developer settings navigation", 0),
])

edit("browser/Reynard/Client/Preferences/RuntimePreferences.swift", [
    (r"\n\s*// Remote Debugging\s*\n\s*RemoteDebuggingSettingController\.applyRemoteDebugging\(\)\s*", "\n", "runtime remote-debugging preference application", 0),
])

edit("browser/Reynard/Client/Preferences/BrowserPreferences.swift", [
    (r"(?m)^\s*key\(\"DeveloperSettings\", \"remoteDebuggingEnabled\"\): false,\s*\n", "", "remote-debugging enabled default", 0),
    (r"(?m)^\s*key\(\"DeveloperSettings\", \"remoteDebuggingPort\"\): 6000,\s*\n", "", "remote-debugging port default", 0),
    (r"(?s)    // MARK: - Developer\s*\n    struct DeveloperSettings \{.*?^    \}\s*\n", "", "DeveloperSettings accessors", re.M),
])

(root / "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/DeveloperPreferencesViewController.swift").write_text("// Remote debugging UI removed from the optimized iOS build.\n")
(root / "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/RemoteDebuggingSettingController.swift").write_text("// Remote debugging runtime integration removed from the optimized iOS build.\n")
print("Removed remote-debugging settings entry, UI implementation, persisted preferences, and runtime preference application.")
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
