diff --git a/tools/validate-overrides.sh b/tools/validate-overrides.sh
--- a/tools/validate-overrides.sh
+++ b/tools/validate-overrides.sh
@@ -39,5 +39,14 @@
 done
 
 # App-level preferences and settings UI.
+require "browser/Reynard/Client/Startup/BrowserUpdates.swift" 'URLSession.shared.dataTask(with: request)'
+require "browser/Reynard/Client/Startup/BrowserUpdates.swift" 'request.timeoutInterval = 8'
+require "browser/Reynard/Client/Startup/BrowserUpdates.swift" 'data.count <= Self.maximumSourceDataSize'
+require "browser/Reynard/Client/Startup/BrowserUpdates.swift" '(200...299).contains(response.statusCode)'
+if grep -Fq 'Data(contentsOf: url)' "$SOURCE_ROOT/browser/Reynard/Client/Startup/BrowserUpdates.swift"; then
+  echo "Validation failed: update feed still uses an unbounded synchronous data load." >&2
+  exit 1
+fi
+
 require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'return .lastTab'
 require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'HomepageOpeningScreen.lastTab.rawValue'
