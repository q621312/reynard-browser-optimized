#!/usr/bin/env python3
from pathlib import Path
import re, sys
root=Path(sys.argv[1])
def rm(rel, pat, label):
 p=root/rel
 s=p.read_text()
 s,n=re.subn(pat,"",s,count=1,flags=re.M)
 if n!=1: raise SystemExit(f"{label}: expected one match, got {n}")
 p.write_text(s)
S="browser/Reynard/Client/Interface/Library/Settings/SettingsViewController.swift"
for pat,label in [
 (r"^        case updates\n","enum"),
 (r'^            case \.updates:\n                return SettingsSectionText\(headerTitle: NSLocalizedString\("Update Available", comment: ""\)\)\n',"header"),
 (r"^    private let updatesSection = UpdatesSettingsSection\(\)\n","instance"),
 (r"^    private var allowUpdate: Bool \{\n[\s\S]*?^    \}\n","allowUpdate"),
 (r"^        if !BrowserUpdates\.shared\.hasUpdate \{\n            hiddenSections\.insert\(\.updates\)\n        \}\n","visibility"),
 (r"^        case \.updates:\n            return updatesSection\.rowCount\(allowUpdate: allowUpdate\)\n","rows"),
 (r"^        case \.updates:\n            return updatesSection\.cell\(\n                at: indexPath\.row,\n                allowUpdate: allowUpdate,\n                tintColor: view\.tintColor\n            \)\n","cell"),
 (r"^        case \.updates:\n            updatesSection\.selectRow\(at: indexPath\.row, allowUpdate: allowUpdate, from: self\)\n","select"),
 (r"^        case \.updates where !allowUpdate:\n            return updatesSection\.unsupportedUpdatesFooterView\(\)\n        case \.updates where updatesSection\.installedThroughTrollStore:\n            return updatesSection\.trollStoreFooterView\(\)\n","footer"),
 (r"^    override func tableView\(_ tableView: UITableView, heightForRowAt indexPath: IndexPath\) -> CGFloat \{\n[\s\S]*?^    \}\n","row height")
]: rm(S,pat,"settings "+label)

L="browser/Reynard/Client/Interface/Library/LibraryViewController.swift"
rm(L,r"^        observeAppUpdateBadge\(\)\n","library observer call")
rm(L,r"^    private func observeAppUpdateBadge\(\) \{\n[\s\S]*?^    \}[ \t]*\n","library observer")
rm(L,r"^    // MARK: - Badges\n[\s\S]*?^    \}\n","library badge")

B="browser/Reynard/Client/Interface/BrowserViewController.swift"
rm(B,r"^        applyUpdateMenuButtonBadge\(\)\n","browser badge call")
rm(B,r"^        NotificationCenter\.default\.addObserver\(\n            self,\n            selector: #selector\(applyUpdateMenuButtonBadge\),\n            name: \.appUpdateAvailable,\n            object: nil\n        \)\n","browser observer")
rm(B,r"^    @objc func applyUpdateMenuButtonBadge\(\) \{\n        browserChrome\.setMenuButtonIndicatesUpdate\(BrowserUpdates\.shared\.hasUpdate\)\n    \}\n","browser badge")

for f in ["browser/Reynard/Client/Interface/Chrome/BrowserChrome.swift","browser/Reynard/Client/Interface/Chrome/Toolbar/TopToolbar.swift","browser/Reynard/Client/Interface/Chrome/Toolbar/BottomToolbar.swift"]:
 rm(f,r"^    func setMenuButtonIndicatesUpdate\(_ hasUpdate: Bool\) \{\n[\s\S]*?^    \}\n","toolbar badge")

rm("browser/Reynard/Client/Interface/Homepage/Sections/HomepageSection.swift",r"^    case updateAvailable\n","homepage enum")
rm("browser/Reynard/Client/Interface/Homepage/HomepageRootViewController.swift",r"^        case \.recommendation\(\.updateAvailable\):\n[\s\S]*?^            return viewController\n","homepage update case")

D="browser/Reynard/Client/Interface/Homepage/Sections/Recommendations/DonationRecommendationViewController.swift"
rm(D,r"^        observeUpdates\(\)\n","donation observer call")
rm(D,r"^    private func observeUpdates\(\) \{\n[\s\S]*?^    \}[ \t]*\n","donation observer")
rm(D,r"^    @objc private func appUpdateAvailable\(\) \{\n        updateRecommendationState\(\)\n    \}\n","donation handler")
rm(D,r"^        if UpdateAvailableViewController\.isRecommendationShown\(\n            isPrivateBrowsing: isPrivateBrowsing,\n            contentMode: contentMode\n        \) \{\n            return false\n        \}\n","donation gate")
rm(D,r"^    deinit \{\n        NotificationCenter\.default\.removeObserver\(self\)\n    \}[ \t]*\n","donation observer teardown")

rm("browser/Reynard/Client/Extensions/Notifications.swift",r'^    static let appUpdateAvailable = Notification\.Name\("Settings\.AppUpdateAvailable"\)\n',"notification")

for rel in [
 "browser/Reynard/Client/Startup/BrowserUpdates.swift",
 "browser/Reynard/Client/Interface/Homepage/Sections/UpdateAvailable/UpdateAvailableViewController.swift",
 "browser/Reynard/Client/Interface/Library/Settings/Sections/Updates/UpdatesSettingsSection.swift",
 "browser/Reynard/Client/Interface/Library/Settings/Sections/Updates/UpdateReleaseNotesCell.swift"]:
 p=root/rel
 if not p.is_file(): raise SystemExit("missing expected updater source: "+rel)
 p.unlink()

forbidden=["BrowserUpdates","appUpdateAvailable","UpdateAvailableViewController","UpdatesSettingsSection","UpdateReleaseNotesCell","setMenuButtonIndicatesUpdate","applyUpdateMenuButtonBadge","observeAppUpdateBadge","HomepageRecommendation.updateAvailable"]
left=[]
for p in (root/"browser/Reynard/Client").rglob("*"):
 if p.is_file() and p.suffix in {".swift",".m",".mm",".h",".cpp",".js",".mjs"}:
  s=p.read_text(errors="ignore")
  for token in forbidden:
   if token in s: left.append(f"{p.relative_to(root)}: {token}")
if left: raise SystemExit("update references remain:\n"+"\n".join(left))
print("Removed updater feed manager, update settings/release notes, homepage card, badges, and observers.")
