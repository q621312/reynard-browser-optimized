#!/usr/bin/env python3
"""Exclude the standalone about:processes diagnostics page from UIKit builds."""
from pathlib import Path
import subprocess
import sys

gecko = Path(sys.argv[1]).resolve()
build_file = gecko / "toolkit/components/moz.build"
source = build_file.read_text()
entry = '    "aboutprocesses",\n'
if source.count(entry) != 1:
    raise SystemExit(f"Expected one aboutprocesses build entry, found {source.count(entry)}")
source = source.replace(entry, "")
guard = '''\n# The about:processes diagnostics UI is not part of the iOS browser surface.
# Keep it available on desktop/Android targets.
if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":
    DIRS += ["aboutprocesses"]
'''
if 'DIRS += ["aboutprocesses"]' in source:
    raise SystemExit("aboutprocesses already has a separate build entry")
build_file.write_text(source.rstrip() + guard)

# A page-local implementation may reference its own modules, but no other
# runtime source may depend on this diagnostic page or its implementation.
result = subprocess.run(
    [
        "git", "-C", str(gecko), "grep", "-n", "-E",
        "about:processes|aboutprocesses|ProcessViewer",
        "--", ".",
        ":!toolkit/components/aboutprocesses/**",
        ":!**/test/**", ":!**/tests/**", ":!**/testing/**",
        ":!**/docs/**", ":!**/*.md", ":!**/*.rst",
        ":!**/*.toml", ":!**/*.yml", ":!**/*.yaml",
    ],
    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
)
if result.returncode not in (0, 1):
    raise SystemExit(result.stderr or "git grep failed during about:processes reference audit")
if result.stdout.strip():
    raise SystemExit("Unexpected external about:processes runtime references:\\n" + result.stdout)

updated = build_file.read_text()
if updated.count('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    DIRS += ["aboutprocesses"]') != 1:
    raise SystemExit("aboutprocesses UIKit exclusion guard is missing or duplicated")
if updated.count('"aboutprocesses"') != 1:
    raise SystemExit("aboutprocesses build entry is missing or duplicated")

print("Excluded the standalone about:processes diagnostics UI from UIKit builds.")
print("Verified no external runtime references; non-UIKit builds retain the page.")
