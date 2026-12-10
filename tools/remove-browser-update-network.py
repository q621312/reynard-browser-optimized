#!/usr/bin/env python3
"""Remove the unused upstream update-feed downloader while preserving source API compatibility."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
path = root / "browser/Reynard/Client/Startup/BrowserUpdates.swift"
if not path.is_file():
    raise SystemExit(f"Missing expected updater source: {path}")

source = path.read_text()
marker = "UPDATE_FEED_REMOVED_FOR_LOW_RESOURCE_BUILD"
if marker in source:
    print("Already applied: browser update-feed implementation removed")
    raise SystemExit(0)

required_upstream_symbols = [
    "private static let sourceURL",
    "private func fetchUpdates()",
    "Data(contentsOf: url)",
    "NotificationCenter.default.post(name: .appUpdateAvailable",
]
missing = [symbol for symbol in required_upstream_symbols if symbol not in source]
if missing:
    raise SystemExit(
        "Refusing to replace unexpected BrowserUpdates.swift; missing upstream anchors: "
        + ", ".join(missing)
    )

replacement = """import Foundation

// UPDATE_FEED_REMOVED_FOR_LOW_RESOURCE_BUILD
// This build is updated externally. Keep the small read-only surface required
// by existing UI source, but do not create background network work, parse feeds,
// post update notifications, or delete user files during initialization.
final class BrowserUpdates: NSObject {
    static let shared = BrowserUpdates()

    private(set) var hasUpdate = false
    private(set) var latestVersion = ""
    private(set) var sourceData: Data?
    var cachedReleaseNotes: NSAttributedString?

    private override init() {
        super.init()
    }
}
"""
path.write_text(replacement)
print("Removed: updater feed networking, JSON parsing, notification dispatch, and startup file deletion")
