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
        "            // Avoid a duplicate flush while the background snapshot task is running.",
        "            session.setActive(isForeground, flushOnDeactivation: isForeground || (!didPersistSessionStateForBackground && sessionStateBackgroundTask == .invalid))",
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
    for replacement in replacements:
        if len(replacement) == 2:
            old, new = replacement
        elif len(replacement) == 3:
            # A three-part entry separates an explanatory comment from the
            # replacement statement; join them as distinct source lines.
            old = replacement[0]
            new = "\n".join(replacement[1:])
        else:
            raise SystemExit(f"{label} override refused: invalid replacement entry")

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

  # Remove user-facing third-party WebExtension management while retaining the
  # built-in Reader View extension bridge used by ReaderModeController.
  if [[ "$name" == "0010-disable-third-party-addons.patch" ]]; then
    python3 - "$SOURCE_ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])

def transform(path, replacements, label):
    file = root / path
    source = file.read_text()
    for old, new, marker in replacements:
        if marker in source:
            continue
        count = source.count(old)
        if count != 1:
            raise SystemExit(f"{label} refused at {marker}: expected one exact source block, found {count}")
        source = source.replace(old, new, 1)
    file.write_text(source)

# Remove the Add-ons destination from General Settings.
transform(
    "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift",
    [
        ("        case addons\n", "        // Third-party add-ons are disabled in this build.\n", "Third-party add-ons are disabled in this build"),
        ("        case .addons:\n            return SettingsViewUtils.disclosureCell(title: NSLocalizedString(\"Add-ons\", comment: \"\"))\n", "", "Add-ons settings cell removed"),
        ("        case .addons:\n            destination = AddonsPreferencesViewController()\n", "", "Add-ons settings destination removed"),
    ],
    "General settings",
)

# Do not create or start the third-party add-on coordinator at browser startup.
transform(
    "browser/Reynard/Client/Interface/BrowserViewController.swift",
    [
        (
            "    lazy var addonCoordinator = AddonCoordinator(\n"
            "        delegate: self,\n"
            "        sessionManager: sessionManager,\n"
            "        tabManager: tabManager\n"
            "    )\n",
            "",
            "lazy var addonCoordinator removed",
        ),
        (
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
            "        \n",
            "",
            "addon coordinator startup removed",
        ),
    ],
    "Browser startup",
)

# Keep the AddressBarDelegate contract but expose no third-party add-on items.
transform(
    "browser/Reynard/Client/Interface/BrowserViewController+AddressBar.swift",
    [
        ("        addonCoordinator.prepareMenuIcons()\n", "", "addon menu icon preparation removed"),
        (
            "        addonCoordinator.currentSiteMenuItems().map { item in\n"
            "            AddressBarMenu.AddonItem(\n"
            "                menuItem: item,\n"
            "                image: addonCoordinator.menuIcon(for: item.addon)\n"
            "            )\n"
            "        }",
            "        []",
            "third-party address bar actions disabled",
        ),
        (
            "        addonCoordinator.activateMenuItem(item)",
            "        // third-party action activation disabled\n        _ = item",
            "third-party action activation disabled",
        ),
    ],
    "Address bar",
)

# Remove per-tab add-on action updates and .xpi interception.
transform(
    "browser/Reynard/Client/Interface/BrowserViewController+TabManager.swift",
    [
        ("        addonCoordinator.handleTabSelectionChange(from: previousTab, to: tab)\n", "", "tab add-on activation removed"),
        ("        addonCoordinator.handleSelectedTabSessionReplacement(from: previousSession, to: replacementSession)\n", "", "session replacement add-on activation removed"),
        (
            "        if addonCoordinator.handleExternalResponse(response) {\n"
            "            return\n"
            "        }\n"
            "        \n",
            "",
            "external XPI interception removed",
        ),
    ],
    "Tab lifecycle",
)

# Block public/user extension installation. Reader View uses ensureBuiltIn(), not install().
transform(
    "browser/GeckoView/Addons/AddonRuntimeCommands.swift",
    [
        (
            "    func install(url: String, installMethod: AddonInstallMethod? = nil) async throws -> Addon {\n"
            "        installCounter += 1\n"
            "        let response = try await GeckoEventDispatcherWrapper.runtimeInstance.query(\n"
            "            type: \"GeckoView:WebExtension:Install\",\n"
            "            message: [\n"
            "                \"locationUri\": url,\n"
            "                \"installId\": \"reynard-\\(installCounter)\",\n"
            "                \"installMethod\": installMethod?.rawValue as Any,\n"
            "            ]\n"
            "        )\n"
            "        guard let payload = response as? [String: Any?],\n"
            "              let addonPayload = payload[\"extension\"] as? [String: Any?] else {\n"
            "            throw GeckoHandlerError(\"Invalid install response\")\n"
            "        }\n"
            "        let addon = upsertAddon(from: addonPayload)\n"
            "        delegate?.addonController(self, didUpdate: addon)\n"
            "        return addon\n"
            "    }",
            "    func install(url: String, installMethod: AddonInstallMethod? = nil) async throws -> Addon {\n"
            "        _ = url\n"
            "        _ = installMethod\n"
            "        throw GeckoHandlerError(\"Third-party add-on installation is disabled in this build\")\n"
            "    }",
            "Third-party add-on installation is disabled in this build",
        ),
    ],
    "Add-on runtime",
)

# No global WebExtension-management event listeners; retain per-session connect/message
# listeners required by the built-in Reader View extension.
transform(
    "browser/GeckoView/Addons/AddonRuntime.swift",
    [
        (
            "        super.init()\n"
            "        for event in AddonRuntimeEvent.allCases {\n"
            "            GeckoEventDispatcherWrapper.runtimeInstance.addListener(type: event.rawValue, listener: self)\n"
            "        }",
            "        super.init()",
            "global AddonRuntime event listener registration removed",
        ),
    ],
    "Add-on runtime event lifecycle",
)

transform(
    "browser/GeckoView/Addons/AddonSession.swift",
    [
        (
            "    let events: [String] = [\n"
            "        \"GeckoView:BrowserAction:Update\",\n"
            "        \"GeckoView:BrowserAction:OpenPopup\",\n"
            "        \"GeckoView:PageAction:Update\",\n"
            "        \"GeckoView:PageAction:OpenPopup\",\n"
            "        \"GeckoView:WebExtension:OpenOptionsPage\",\n"
            "        \"GeckoView:WebExtension:NewTab\",\n"
            "        \"GeckoView:WebExtension:UpdateTab\",\n"
            "        \"GeckoView:WebExtension:CloseTab\",\n"
            "        \"GeckoView:WebExtension:Connect\",\n"
            "        \"GeckoView:WebExtension:Message\",\n"
            "    ]",
            "    let events: [String] = [\n"
            "        \"GeckoView:WebExtension:Connect\",\n"
            "        \"GeckoView:WebExtension:Message\",\n"
            "    ]",
            "only Reader View message bridge events retained",
        ),
    ],
    "Per-session extension events",
)

print("Applied: 0010-disable-third-party-addons.patch (third-party management removed; Reader View retained)")
PY
    continue
  fi

  # Defer session event-listener registration and the Reader View bridge until open.
  # Delegate binding may still instantiate handler objects before open; this change
  # specifically avoids dispatcher registration and AddonRuntime startup for unopened tabs.
  if [[ "$name" == "0009-defer-gecko-session-handler-registration.patch" ]]; then
    python3 - "$SOURCE_ROOT/browser/GeckoView/Session/GeckoSession.swift" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()

def replace_once_or_already(source, old, new, marker, label):
    if marker in source:
        return source
    count = source.count(old)
    if count != 1:
        raise SystemExit(
            f"GeckoSession lazy-handler override refused at {label}: expected one exact anchor, found {count}"
        )
    return source.replace(old, new, 1)

# Keep handler objects lazy, and register their event listeners only when the
# session is actually opened. Registration is one-shot so close/reopen is safe.
source = replace_once_or_already(
    source,
    "    ]\n    \n    // MARK: - Lifecycle\n",
    "    ]\n"
    "\n"
    "    private var didRegisterSessionHandlers = false\n"
    "    private var didRegisterAddonSessionListener = false\n"
    "    \n"
    "    private func registerAddonSessionListenerIfNeeded() {\n"
    "        guard !didRegisterAddonSessionListener else { return }\n"
    "        AddonRuntime.shared.register(sessionListener: addonSessionListener)\n"
    "        didRegisterAddonSessionListener = true\n"
    "    }\n"
    "    \n"
    "    private func registerSessionHandlersIfNeeded() {\n"
    "        guard !didRegisterSessionHandlers else { return }\n"
    "        for sessionHandler in sessionHandlers {\n"
    "            for type in sessionHandler.events {\n"
    "                dispatcher.addListener(type: type, listener: sessionHandler)\n"
    "            }\n"
    "        }\n"
    "        didRegisterSessionHandlers = true\n"
    "    }\n"
    "\n"
    "    // MARK: - Lifecycle\n",
    "private func registerSessionHandlersIfNeeded()",
    "lazy session handler registration method",
)
init_listener_block = (
    "        for sessionHandler in sessionHandlers {\n"
    "            for type in sessionHandler.events {\n"
    "                dispatcher.addListener(type: type, listener: sessionHandler)\n"
    "            }\n"
    "        }\n"
    "        \n"
    "        AddonRuntime.shared.register(sessionListener: addonSessionListener)"
)
if init_listener_block in source:
    if source.count(init_listener_block) != 1:
        raise SystemExit("GeckoSession lazy-handler override refused: ambiguous eager init block")
    source = source.replace(
        init_listener_block,
        "        AddonRuntime.shared.register(sessionListener: addonSessionListener)",
        1,
    )
else:
    # Scope both anchors to GeckoSession: preceding value types also define
    # public init methods, so a file-global search produces a false failure.
    class_start = source.index("public class GeckoSession {")
    init_start = source.index("    public init(", class_start)
    open_start = source.index("    public func open(", init_start)
    if "dispatcher.addListener" in source[init_start:open_start]:
        raise SystemExit("GeckoSession lazy-handler override refused: unexpected eager init listener")
# Move Reader View bridge registration out of init and into GeckoSession.open.
class_start = source.index("public class GeckoSession {")
init_start = source.index("    public init(", class_start)
open_start = source.index("    public func open(", init_start)
addon_registration = "        AddonRuntime.shared.register(sessionListener: addonSessionListener)\n"
init_block = source[init_start:open_start]
if addon_registration in init_block:
    if init_block.count(addon_registration) != 1:
        raise SystemExit("GeckoSession init has ambiguous Reader View bridge registration")
    init_block = init_block.replace(addon_registration, "", 1)
    source = source[:init_start] + init_block + source[open_start:]
elif "AddonRuntime.shared.register(sessionListener: addonSessionListener)" in init_block:
    raise SystemExit("GeckoSession init has malformed Reader View bridge registration")
open_start = source.index("    public func open(", init_start)
open_end = source.index("    public func isOpen()", open_start)
open_block = source[open_start:open_end]
if open_block.count("AddonRuntime.shared.register(sessionListener: addonSessionListener)") > 1:
    raise SystemExit("GeckoSession.open has duplicate Reader View bridge registration")
if "AddonRuntime.shared.register(sessionListener: addonSessionListener)" not in open_block:
    anchor = "        let modules: [String: Bool] = Dictionary("
    inserted = (
        "        registerAddonSessionListenerIfNeeded()\n"
        "        registerSessionHandlersIfNeeded()\n"
        "\n"
        + anchor
    )
    if open_block.count(anchor) != 1:
        raise SystemExit("GeckoSession.open module construction anchor is ambiguous")
    open_block = open_block.replace(anchor, inserted, 1)
    source = source[:open_start] + open_block + source[open_end:]
elif "registerSessionHandlersIfNeeded()" not in open_block:
    raise SystemExit("GeckoSession.open has Reader View registration but no handler registration")
source = replace_once_or_already(
    source,
    "        registerSessionHandlersIfNeeded()\n",
    "        AddonRuntime.shared.register(sessionListener: addonSessionListener)\n"
    "        registerSessionHandlersIfNeeded()\n",
    "AddonRuntime.shared.register(sessionListener: addonSessionListener)",
    "register Reader View bridge only when session opens",
)

source = replace_once_or_already(
    source,
    "        let modules: [String: Bool] = Dictionary(",
    "        registerSessionHandlersIfNeeded()\n"
    "\n"
    "        let modules: [String: Bool] = Dictionary(",
    "        registerSessionHandlersIfNeeded()",
    "register handlers before opening Gecko window",
)

# Refuse partial or unsafe transformations before writing.
required = [
    "private var didRegisterSessionHandlers = false",
    "guard !didRegisterSessionHandlers else { return }",
    "didRegisterSessionHandlers = true",
    "registerSessionHandlersIfNeeded()",
]
if not all(item in source for item in required):
    raise SystemExit("GeckoSession lazy-handler override incomplete; source was not written")
class_start = source.index("public class GeckoSession {")
init_start = source.index("    public init(", class_start)
open_start = source.index("    public func open(", init_start)
if "dispatcher.addListener" in source[init_start:open_start]:
    raise SystemExit("GeckoSession still registers handler listeners during init")
open_end = source.index("    public func isOpen()", open_start)
open_block = source[open_start:open_end]
if open_block.index("registerSessionHandlersIfNeeded()") > open_block.index("GeckoViewOpenWindow("):
    raise SystemExit("GeckoSession listeners must be registered before GeckoViewOpenWindow")

path.write_text(source)
print("Applied: 0009-defer-gecko-session-handler-registration.patch (guarded, idempotent source transformation)")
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
    '        textLabel?.text = NSLocalizedString("Force Hardware Video Decoding (iOS 17+)", comment: "Requests Apple VideoToolbox hardware decoding; the force option requires iOS 17 or later.")\n'
    "        selectionStyle = .none\n"
    "        hardwareSwitch.isOn = Prefs.VideoDecoderSettings.forceHardware\n"
    "        if #available(iOS 17.0, *) {\n"
    "            hardwareSwitch.isEnabled = true\n"
    "        } else {\n"
    "            // The Gecko VideoToolbox force-hardware specification is only\n"
    "            // enabled on iOS 17+; avoid presenting a non-functional control.\n"
    "            hardwareSwitch.isEnabled = false\n"
    "        }\n"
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

  if git apply --reverse --check "$patch_file" >/dev/null 2>&1; then
    echo "Already applied: $name"
    continue
  fi
  git apply --check "$patch_file"
  git apply "$patch_file"
  echo "Applied: $name"
done
