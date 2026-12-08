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
  "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" \
  "browser/Reynard/SceneDelegate.swift" \
  "browser/Reynard/Client/TabManagement/TabManager.swift" \
  "browser/Reynard/Client/Startup/BrowserUpdates.swift" \
  "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" \
  "browser/GeckoView/Session/GeckoSession.swift" \
  "browser/Reynard/Client/SessionManagement/SessionManager.swift" \
  "browser/Reynard.xcodeproj/project.pbxproj" \
  "tools/release/create-ipa.sh" \
  "browser/Reynard/Entitlements/Reynard.private.entitlements" \
  "browser/Helper/Entitlements/Reynard-Helper.private.entitlements" \
  "browser/Reynard/Resources/Info.plist" \
  "browser/Extensions/OpenIn/OpenInViewController.swift" \
  ".github/source.json" \
  "patches/ipc/glue/NSExtensionProcessPriority.mm.patch"; do
  [[ -f "$SOURCE_ROOT/$file" ]] || { echo "Missing expected source file: $file" >&2; exit 1; }
done

require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'return .lastTab'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'HomepageOpeningScreen.lastTab.rawValue'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'key("ScreenAwakeSettings", "enabled"): true'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'UIApplication.shared.isIdleTimerDisabled = newValue'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case screenAwake'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'ScreenAwakeSettingsCell()'
require "browser/Reynard/SceneDelegate.swift" 'UIApplication.shared.isIdleTimerDisabled = Prefs.ScreenAwakeSettings.isEnabled'
require "browser/Reynard/SceneDelegate.swift" 'UIApplication.shared.isIdleTimerDisabled = false'
require "browser/Reynard/Client/TabManagement/TabManager.swift" 'switch HomepageOpeningScreen.lastTab'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" 'let openingScreen = HomepageOpeningScreen.lastTab'
require "browser/Reynard/Client/Interface/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" 'cell.selectionStyle = .none'
require "browser/GeckoView/Session/GeckoSession.swift" 'flushOnDeactivation: Bool = true'
require "browser/GeckoView/Session/GeckoSession.swift" 'if !active && flushOnDeactivation'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'flushOnDeactivation: isForeground || isApplicationActive'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'dispatch_async(ProcessPriorityQueue(), ^{'

for identifier in 'com.r2' 'com.r2.Helper' 'com.r2.OpenIn'; do
  grep -Fq "PRODUCT_BUNDLE_IDENTIFIER = \"$identifier\";" "$SOURCE_ROOT/browser/Reynard.xcodeproj/project.pbxproj" || {
    echo "Expected Xcode bundle identifier missing: $identifier" >&2
    exit 1
  }
done

if grep -Fq '        fetchUpdates()' "$SOURCE_ROOT/browser/Reynard/Client/Startup/BrowserUpdates.swift"; then
  echo "Upstream update check is still invoked from BrowserUpdates.init." >&2
  exit 1
fi

echo "All optimized-source and bundle-identifier checks passed."
