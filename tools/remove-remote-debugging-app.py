#!/usr/bin/env python3
from pathlib import Path
import sys

root = Path(sys.argv[1])

def replace_once(relative, old, new, label):
    path = root / relative
    source = path.read_text()
    if new and new in source:
        return
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one exact block, found {count}")
    path.write_text(source.replace(old, new, 1))

replace_once(
    "browser/Reynard/Client/Preferences/RuntimePreferences.swift",
    "        // Remote Debugging\n        RemoteDebuggingSettingController.applyRemoteDebugging()\n",
    "",
    "runtime activation",
)
replace_once(
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/AdvancedSettingsSection.swift",
    "    enum Row: CaseIterable {\n        case developer\n        case compatibility\n    }",
    "    enum Row: CaseIterable {\n        case compatibility\n    }",
    "advanced row enum",
)
replace_once(
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/AdvancedSettingsSection.swift",
    "        case .developer:\n            return SettingsViewUtils.disclosureCell(title: NSLocalizedString(\"Developer\", comment: \"\"))\n",
    "",
    "developer cell",
)
replace_once(
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/AdvancedSettingsSection.swift",
    "        case .developer:\n            let destination = DeveloperPreferencesViewController()\n            viewController.navigationController?.pushViewController(destination, animated: true)\n",
    "",
    "developer destination",
)
replace_once(
    "browser/Reynard/Client/Preferences/BrowserPreferences.swift",
    "            // Developer\n            key(\"DeveloperSettings\", \"remoteDebuggingEnabled\"): false,\n            key(\"DeveloperSettings\", \"remoteDebuggingPort\"): 6000,\n            \n",
    "",
    "preference defaults",
)

prefs_path = root / "browser/Reynard/Client/Preferences/BrowserPreferences.swift"
prefs = prefs_path.read_text()
start = prefs.find("    // MARK: - Developer\n    struct DeveloperSettings {")
if start >= 0:
    end = prefs.find("    // MARK: - Appearance\n", start)
    if end < 0:
        raise SystemExit("Developer preference section boundary missing")
    prefs_path.write_text(prefs[:start] + prefs[end:])
elif "struct DeveloperSettings" in prefs:
    raise SystemExit("Unexpected partial DeveloperSettings section")

for relative in [
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/DeveloperPreferencesViewController.swift",
    "browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/RemoteDebuggingSettingController.swift",
]:
    path = root / relative
    if path.exists():
        path.unlink()

needles = [
    "RemoteDebuggingSettingController",
    "DeveloperPreferencesViewController",
    "remoteDebuggingEnabled",
    "remoteDebuggingPort",
    "devtools.debugger.remote-enabled",
]
remaining = []
for path in (root / "browser/Reynard/Client").rglob("*"):
    if path.is_file() and path.suffix in {".swift", ".m", ".mm", ".h", ".cpp", ".js", ".mjs"}:
        content = path.read_text(errors="ignore")
        for needle in needles:
            if needle in content:
                remaining.append(f"{path.relative_to(root)}: {needle}")
if remaining:
    raise SystemExit("References remain:\n" + "\n".join(remaining))
print("Removed remote-debugging runtime activation, settings entry, preferences, and implementation files.")
