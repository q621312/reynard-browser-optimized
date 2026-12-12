#!/bin/bash
set -euo pipefail

SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"

require() {
  local file="$1"
  local expected="$2"
  if ! grep -Fq "$expected" "$SOURCE_ROOT/$file"; then
    echo "Validation failed: '$expected' missing from $file" >&2
    exit 1
  fi
}

for file in \
  "browser/Reynard/Client/Preferences/BrowserPreferences.swift" \
  "browser/Reynard/Client/Preferences/RuntimePreferences.swift" \
  "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" \
  "browser/Reynard/SceneDelegate.swift" \
  "browser/Reynard/Client/TabManagement/TabManager.swift" \
  "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" \
  "browser/GeckoView/Session/GeckoSession.swift" \
  "browser/Reynard/Client/SessionManagement/SessionManager.swift" \
  "browser/Reynard/Client/Stores/FaviconStore.swift" \
  "browser/Reynard.xcodeproj/project.pbxproj" \
  "tools/release/create-ipa.sh" \
  "browser/Reynard/Entitlements/Reynard.private.entitlements" \
  "browser/Helper/Entitlements/Reynard-Helper.private.entitlements" \
  "browser/Reynard/Resources/Info.plist" \
  "browser/Extensions/OpenIn/OpenInViewController.swift" \
  ".github/source.json" \
  "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" \
  "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" \
  "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp"; do
  [[ -f "$SOURCE_ROOT/$file" ]] || { echo "Missing expected source file: $file" >&2; exit 1; }
done

# App-level preferences and settings UI.
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'return .lastTab'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'HomepageOpeningScreen.lastTab.rawValue'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'key("ScreenAwakeSettings", "enabled"): true'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'key("VideoDecoderSettings", "forceHardware"): true'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'media.apple.hardware-video-decoding.force'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case screenAwake'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'ScreenAwakeSettingsCell()'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case videoDecoding'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'VideoDecoderSettingsCell()'
require "browser/Reynard/Client/Preferences/RuntimePreferences.swift" 'media.apple.hardware-video-decoding.force'
require "browser/Reynard/SceneDelegate.swift" 'UIApplication.shared.isIdleTimerDisabled = Prefs.ScreenAwakeSettings.isEnabled'
require "browser/Reynard/SceneDelegate.swift" 'UIApplication.shared.isIdleTimerDisabled = false'

# Existing startup/session behavior and background flush coalescing.
require "browser/Reynard/Client/TabManagement/TabManager.swift" 'switch HomepageOpeningScreen.lastTab'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" 'let openingScreen = HomepageOpeningScreen.lastTab'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" 'cell.selectionStyle = .none'
require "browser/GeckoView/Session/GeckoSession.swift" 'flushOnDeactivation: Bool = true'
require "browser/GeckoView/Session/GeckoSession.swift" 'if !active && flushOnDeactivation'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'didPersistSessionStateForBackground'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'flushOnDeactivation: isForeground || !didPersistSessionStateForBackground'

# Favicon cache maintenance must not run a full expiry sweep on every read.
require "browser/Reynard/Client/Stores/FaviconStore.swift" 'private static let pruneInterval: TimeInterval = 24 * 60 * 60'
require "browser/Reynard/Client/Stores/FaviconStore.swift" 'private var lastPruneAt: Date?'
require "browser/Reynard/Client/Stores/FaviconStore.swift" 'Self.pruneInterval'

# Gecko-side patches must be present in the Firefox submodule after apply-patches.sh.
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'dispatch_async(ProcessPriorityQueue(), ^{'
require "patches/toolkit/components/extensions/0001-disable-native-messaging-on-ios.patch" 'NativeMessaging.sys.mjs'
require "engine/firefox/toolkit/components/extensions/moz.build" 'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":'
require "engine/firefox/toolkit/components/extensions/moz.build" 'EXTRA_JS_MODULES += ["NativeMessaging.sys.mjs"]'
require "engine/firefox/toolkit/components/extensions/moz.build" 'nsINativeMessagingPortal.idl'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" 'CreateDecoderSpecification(bool aRequireHardware)'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'media.apple.hardware-video-decoding.force'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'retrying with Gecko default selection'

if [[ -e "$SOURCE_ROOT/patches/dom/media/platforms/apple/AppleVTDecoder.zz-video-diagnostics.patch" ]]; then
  echo "Redundant per-frame decoder diagnostics patch must not be installed." >&2
  exit 1
fi

for identifier in 'com.r2' 'com.r2.Helper' 'com.r2.OpenIn'; do
  grep -Fq "PRODUCT_BUNDLE_IDENTIFIER = \"$identifier\";" "$SOURCE_ROOT/browser/Reynard.xcodeproj/project.pbxproj" || {
    echo "Expected Xcode bundle identifier missing: $identifier" >&2
    exit 1
  }
done

# Remove third-party add-on management entry points while preserving Gecko's
# built-in Reader View event bridge and runtime.
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case .browsing'
if grep -Fq 'case .addons' "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift"; then
  echo "Third-party add-ons settings entry is still exposed." >&2
  exit 1
fi
# The dead third-party add-on coordinator/router and address-bar menu are removed.
python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
removed = (
    "browser/Reynard/Client/Interface/Addons/AddonCoordinator.swift",
    "browser/Reynard/Client/Interface/Addons/AddonEventRouter.swift",
    "browser/Reynard/Client/Interface/Addons/AddonMenuItem.swift",
    "browser/Reynard/Client/Interface/BrowserViewController+Addons.swift",
)
for relative in removed:
    if (root / relative).exists():
        raise SystemExit(f"Dead third-party add-on coordinator source remains: {relative}")

for relative in (
    "browser/Reynard/Client/Interface/BrowserViewController.swift",
    "browser/Reynard/Client/Interface/BrowserViewController+AddressBar.swift",
    "browser/Reynard/Client/Interface/Chrome/AddressBar/AddressBar.swift",
    "browser/Reynard/Client/Interface/Chrome/AddressBar/AddressBarMenu.swift",
):
    source = (root / relative).read_text()
    for forbidden in ("AddonCoordinator", "AddonEventRouter", "AddonMenuItem", "AddonItem", "addonsMenu", "addressBarAddonItems", "didSelectAddon"):
        if forbidden in source:
            raise SystemExit(f"Third-party add-on menu integration remains in {relative}: {forbidden}")

address_bar = (root / "browser/Reynard/Client/Interface/Chrome/AddressBar/AddressBar.swift").read_text()
menu = (root / "browser/Reynard/Client/Interface/Chrome/AddressBar/AddressBarMenu.swift").read_text()
if "private var pageMenu: UIMenu?" not in address_bar or "AddressBarMenu.makeMenu(" not in address_bar:
    raise SystemExit("Ordinary address-bar page menu was not preserved")
for required in ("onShowReader", "onFindInPage", "onPageZoom", "onChangeWebsiteMode"):
    if required not in address_bar and required not in menu:
        raise SystemExit(f"Ordinary page-menu action missing after add-on menu removal: {required}")
if "downloadsCoordinator.process(response, for: tab)" not in (root / "browser/Reynard/Client/Interface/BrowserViewController+TabManager.swift").read_text():
    raise SystemExit("Normal browser downloads are no longer connected")
for path in root.rglob("*.swift"):
    source = path.read_text()
    for forbidden in ("AddonCoordinator", "AddonEventRouter", "AddonMenuItem"):
        if forbidden in source:
            raise SystemExit(f"Residual third-party add-on runtime/menu reference in {path.relative_to(root)}: {forbidden}")
print("Dead third-party coordinator/router and address-bar add-on menu removed; normal page menu and downloads remain.")
PY

# Orphaned third-party add-on management, permission, popup, update, and backup
# implementation is deleted after all entry points have been removed.
python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
removed = (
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
    "browser/Reynard/Client/UserData/Addons/AddonCatalog.swift",
    "browser/Reynard/Client/UserData/Addons/AddonDataFile.swift",
    "browser/Reynard/Client/UserData/Addons/AddonDataModels.swift",
    "browser/Reynard/Client/UserData/Addons/AddonExporter.swift",
    "browser/Reynard/Client/UserData/Addons/AddonImporter.swift",
    "browser/Reynard/Client/UserData/Addons/AddonVersionOrder.swift",
    "browser/Reynard/Client/Utilities/SVGIconRenderer.swift",
)
for relative in removed:
    if (root / relative).exists():
        raise SystemExit(f"Orphaned third-party add-on source was not removed: {relative}")

utils = (root / "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ImportExportViewUtils.swift").read_text()
if "AddonDataError" in utils:
    raise SystemExit("Dead add-on data error presentation remains in ImportExportViewUtils.swift")
if "Archive.ArchiveError" not in utils:
    raise SystemExit("Normal ZIP archive error presentation was accidentally removed")

for path in root.rglob("*.swift"):
    source = path.read_text()
    for forbidden in (
        "AddonErrorPresenter", "AddonIconLoader", "AddonPermissionSupport",
        "AddonPermissionPromptViewController", "AddonPopupViewController",
        "AddonUpdateCoordinator", "AddonDetailsPreferencesViewController",
        "AddonInformationPreferencesViewController", "AddonPermissionsPreferencesViewController",
        "AddonCatalog", "AddonDataFile", "AddonDataError", "AddonDataRecord",
        "AddonDataMetadata", "AddonExporter", "AddonImporter", "AddonVersionOrder",
        "SVGIconRenderer",
    ):
        if forbidden in source:
            raise SystemExit(f"Residual dead add-on dependency in {path.relative_to(root)}: {forbidden}")

reader = (root / "browser/Reynard/Client/SessionManagement/ReaderMode/ReaderModeController.swift").read_text()
for required in (
    'private static let extensionID = "readerview@mozac.org"',
    "AddonRuntime.shared.ensureBuiltIn(",
    "session.setAddonMessageDelegate(",
    "AddonPortDelegate",
):
    if required not in reader:
        raise SystemExit(f"Built-in Reader View runtime was damaged by add-on UI removal: {required}")
print("Orphaned add-on UI/data implementation removed; ZIP export handling and built-in Reader View remain.")
PY

# Third-party add-on backup routes are removed; Reader View remains built in.
python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
checks = {
    "browser/Reynard/Client/UserData/UserDataModels.swift": [
        "case extensions", "AddonImportReport", "unsupportedSafariExtensions"
    ],
    "browser/Reynard/Client/UserData/UserDataImporter.swift": [
        "AddonImporter.importAddons", "case .extensions", "case .safariExtensions", "return .extensions",
        "case safariExtensions"
    ],
    "browser/Reynard/Client/UserData/UserDataExporter.swift": [
        "AddonExporter.exportAddons", "case .extensions", "types == [.extensions]"
    ],
    "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ImportExportViewUtils.swift": [
        "case .extensions", "Add-ons"
    ],
    "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ExportPreferencesViewController.swift": [
        "AddonRuntime.shared.list", "case .extensions", "Add-ons"
    ],
    "browser/Reynard/Client/Interface/Library/Settings/Sections/DataManagement/Import+Export/ImportDataSummary.swift": [
        "case .extensions", "hasUnrestoredAddonSettings", ".extensions"
    ],
}
for relative, needles in checks.items():
    source = (root / relative).read_text()
    for needle in needles:
        if needle in source:
            raise SystemExit(f"Third-party add-on backup route remains in {relative}: {needle}")

importer = (root / "browser/Reynard/Client/UserData/UserDataImporter.swift").read_text()
if 'case "extensions":' not in importer or "throw UserDataError.unsupportedFile" not in importer:
    raise SystemExit("Legacy extension JSON is not explicitly rejected by the importer.")

reader = (root / "browser/Reynard/Client/SessionManagement/ReaderMode/ReaderModeController.swift").read_text()
for required in (
    'private static let extensionID = "readerview@mozac.org"',
    "AddonRuntime.shared.ensureBuiltIn(",
    "session.setAddonMessageDelegate(",
    "AddonPortDelegate",
):
    if required not in reader:
        raise SystemExit(f"Built-in Reader View integration is missing: {required}")
print("Third-party add-on backup routes are disabled; built-in Reader View remains connected.")
PY

# Remote debugging is not a supported feature in this TrollStore build.
advanced="$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/AdvancedSettingsSection.swift"
runtime="$SOURCE_ROOT/browser/Reynard/Client/Preferences/RuntimePreferences.swift"
prefs="$SOURCE_ROOT/browser/Reynard/Client/Preferences/BrowserPreferences.swift"
if grep -Eq 'case \.developer|DeveloperPreferencesViewController' "$advanced"; then
  echo "Remote debugging settings entry remains exposed." >&2
  exit 1
fi
grep -Fq 'case .compatibility:' "$advanced" || { echo "Compatibility settings entry was removed." >&2; exit 1; }
if grep -Eq 'RemoteDebuggingSettingController|devtools\.debugger\.remote-enabled' "$runtime" "$prefs"; then
  echo "Remote debugging runtime preference remains active." >&2
  exit 1
fi
for file in \
  "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/DeveloperPreferencesViewController.swift" \
  "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/RemoteDebuggingSettingController.swift"; do
  if grep -Eq 'remoteDebugging|RemoteDebugging|devtools\.debugger' "$file"; then
    echo "Dead remote-debugging implementation remains in $file." >&2
    exit 1
  fi
done
echo "Remote debugging UI and runtime preferences removed; Compatibility settings retained."

echo "All optimized app and Gecko source checks passed."

# In-app updates are handled outside this TrollStore build. The settings UI and
# its IPA download/install implementation must be absent, not merely hidden.
python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
settings_path = root / "browser/Reynard/Client/Interface/Library/Settings/SettingsViewController.swift"
settings = settings_path.read_text()
for forbidden in (
    "UpdatesSettingsSection", "UpdateReleaseNotesCell", "updatesSection",
    "allowUpdate", "BrowserUpdates.shared", ".updates",
):
    if forbidden in settings:
        raise SystemExit(f"In-app update settings reference remains: {forbidden}")

for relative in (
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Updates/UpdatesSettingsSection.swift",
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Updates/UpdateReleaseNotesCell.swift",
):
    if (root / relative).exists():
        raise SystemExit(f"In-app update UI source was not removed: {relative}")

for required in ("case .jit:", "case .general:", "case .privacy:", "case .dataManagement:", "case .advanced:", "case .about:"):
    if required not in settings:
        raise SystemExit(f"Non-update settings section was damaged: {required}")
print("In-app update settings and IPA download UI removed; remaining settings sections retained.")
PY


# In-app updater surfaces and their notification/badge consumers are removed.
python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
removed = (
    "browser/Reynard/Client/Interface/Homepage/Sections/UpdateAvailable/UpdateAvailableViewController.swift",
    "browser/Reynard/Client/Startup/BrowserUpdates.swift",
)
for relative in removed:
    if (root / relative).exists():
        raise SystemExit(f"Obsolete updater source remains: {relative}")

homepage_section = (root / "browser/Reynard/Client/Interface/Homepage/Sections/HomepageSection.swift").read_text()
for required in ("case performance",):
    if required not in homepage_section:
        raise SystemExit(f"Non-update homepage recommendation was removed: {required}")
if "updateAvailable" in homepage_section:
    raise SystemExit("Obsolete update recommendation enum case remains")

homepage_root = (root / "browser/Reynard/Client/Interface/Homepage/HomepageRootViewController.swift").read_text()
for required in (".recommendation(.performance)",):
    if required not in homepage_root:
        raise SystemExit(f"Homepage recommendation routing was damaged: {required}")
if "UpdateAvailableViewController" in homepage_root:
    raise SystemExit("Homepage still routes to the removed update card")

homepage_preferences = (root / "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift").read_text()
if "newUpdates" in homepage_preferences or "showsNewUpdates" in homepage_preferences:
    raise SystemExit("Obsolete homepage New Updates preference remains")
for required in ("recommendationsSwitch", "showWallpaperSwitch"):
    if required not in homepage_preferences:
        raise SystemExit(f"Non-update homepage preference was damaged: {required}")

preferences = (root / "browser/Reynard/Client/Preferences/BrowserPreferences.swift").read_text()
if "showsNewUpdates" in preferences:
    raise SystemExit("Obsolete showsNewUpdates preference storage/accessor remains")

removed_donation = root / "browser/Reynard/Client/Interface/Homepage/Sections/Recommendations/DonationRecommendationViewController.swift"
if removed_donation.exists():
    raise SystemExit("Orphaned donation recommendation controller remains after donation UI removal")

for relative in (
    "browser/Reynard/Client/Extensions/Notifications.swift",
    "browser/Reynard/Client/Interface/Library/LibraryViewController.swift",
    "browser/Reynard/Client/Interface/BrowserViewController.swift",
    "browser/Reynard/Client/Interface/Chrome/BrowserChrome.swift",
    "browser/Reynard/Client/Interface/Chrome/Toolbar/TopToolbar.swift",
    "browser/Reynard/Client/Interface/Chrome/Toolbar/BottomToolbar.swift",
):
    source = (root / relative).read_text()
    for forbidden in (
        "appUpdateAvailable", "observeAppUpdateBadge", "markSettingsUpdateAvailable",
        "applyUpdateMenuButtonBadge", "setMenuButtonIndicatesUpdate",
    ):
        if forbidden in source:
            raise SystemExit(f"Update notification/badge reference remains in {relative}: {forbidden}")

for path in root.rglob("*.swift"):
    source = path.read_text()
    for forbidden in (
        "BrowserUpdates", "UpdateAvailableViewController", "showsNewUpdates",
        "newUpdatesSwitch", "appUpdateAvailable", "applyUpdateMenuButtonBadge",
        "markSettingsUpdateAvailable", "setMenuButtonIndicatesUpdate",
        "DonationRecommendationViewController",
    ):
        if forbidden in source:
            raise SystemExit(f"Residual updater dependency in {path.relative_to(root)}: {forbidden}")

print("Obsolete updater/card/preferences/notification/badge implementation removed; performance recommendation retained; previously disabled donation UI removed.")
PY

# Under critical memory pressure, retain only the most recently selected inactive Gecko session.
python3 - "$SOURCE_ROOT/browser/Reynard/Client/TabManagement/TabManager.swift" <<'PY'
from pathlib import Path
import sys

source = Path(sys.argv[1]).read_text()
if source.count("private let minimumActiveTabCount = 1") != 1:
    raise SystemExit("Inactive-tab retention must be exactly one session under memory pressure.")
if "private let minimumActiveTabCount = 3" in source:
    raise SystemExit("Original three-session inactive-tab retention remains.")

def body_after(signature, label):
    if source.count(signature) != 1:
        raise SystemExit(f"Expected exactly one {label} implementation.")
    return source.split(signature, 1)[1].split("\n    }", 1)[0]

suspend_inactive = body_after("func suspendInactiveTabs() {", "suspendInactiveTabs")
for required in (
    ".filter { $0 !== selectedTab && $0.session.isOpen() }",
    ".sorted { $0.state.selectionOrder > $1.state.selectionOrder }",
    ".dropFirst(minimumActiveTabCount)",
    "suspend(tab)",
    "persistState()",
):
    if required not in suspend_inactive:
        raise SystemExit(f"Inactive-tab suspension policy lost required behavior: {required}")

suspension = body_after("private func suspend(_ tab: Tab) {", "suspend")
for required in (
    "tab.session.currentSessionState",
    "tab.state.tabSessionState = sessionState",
    "sessionManager.close(tab.session)",
    "prepareRestoration(for: tab)",
):
    if required not in suspension:
        raise SystemExit(f"Suspension no longer preserves restorable state: {required}")

restoration = body_after("private func restoreTabIfNeeded(_ tab: Tab) {", "restoreTabIfNeeded")
if "tab.session.restoreState(sessionState)" not in restoration:
    raise SystemExit("Suspended Gecko session no longer restores its serialized navigation state.")

print("Memory-pressure policy retains one inactive session plus the selected tab; session state capture, close, and restoration paths remain intact.")
PY

# Bound in-memory navigation-history thumbnail retention to the adjacent entries
# actually consumed by the back/forward preview UI.
python3 - "$SOURCE_ROOT/browser/Reynard/Client/Stores/NavigationHistoryStore.swift" "$SOURCE_ROOT/browser/Reynard/Client/TabManagement/Tab.swift" <<'PY'
from pathlib import Path
import sys

store = Path(sys.argv[1]).read_text()
tab = Path(sys.argv[2]).read_text()

if store.count("private let keptEntriesPerSide = 1") != 1:
    raise SystemExit("Navigation-history thumbnail cache must retain only one adjacent entry per side.")
if "private let keptEntriesPerSide = 5" in store:
    raise SystemExit("Original five-entry-per-side thumbnail retention remains.")
if "history[lowerBound...upperBound]" not in store:
    raise SystemExit("Navigation-history thumbnail cache no longer retains a bounded history window.")
if "thumbnail(for: sessionState.backHistory.first?.identifier, in: id)" not in tab:
    raise SystemExit("Back-navigation preview no longer requests its adjacent history entry.")
if "thumbnail(for: sessionState.forwardHistory.first?.identifier, in: id)" not in tab:
    raise SystemExit("Forward-navigation preview no longer requests its adjacent history entry.")
if "thumbnails[tabID] = tabThumbnails" not in store or "tabThumbnails[entry] = thumbnailData" not in store:
    raise SystemExit("Thumbnail insertion/pruning behavior changed; re-audit before accepting the cache cap.")

print("Navigation-history thumbnail cache is bounded to the current entry plus one adjacent entry on each side, matching back/forward preview lookups.")
PY
