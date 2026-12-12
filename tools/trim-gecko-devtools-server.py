#!/usr/bin/env python3
"""Exclude the unused DevTools remote-debugging server from UIKit builds."""
from pathlib import Path
import subprocess
import sys

gecko = Path(sys.argv[1]).resolve()
build_file = gecko / "devtools/moz.build"
source = build_file.read_text()

old = '''DIRS += [
    "platform",
    "server",
    "shared",
    "startup",
]
'''
new = '''DIRS += ["platform"]

# iOS has no DevTools client or remote-debugging entry point. Keep the server
# for other Gecko targets, but do not package its actors/connectors/socket code
# into the UIKit build.
if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":
    DIRS += ["server"]

DIRS += [
    "shared",
    "startup",
]
'''
if source.count(old) != 1:
    raise SystemExit(f"Expected one canonical DevTools DIRS block, found {source.count(old)}")
source = source.replace(old, new)
build_file.write_text(source)

# Check runtime imports outside DevTools itself. The two excluded references
# are known conditional paths: GeckoView's Android USB debugger is now guarded
# off for UIKit, and background-task actors are not built unless explicitly
# enabled (the iOS build script does not enable them).
result = subprocess.run(
    [
        "git", "-C", str(gecko), "grep", "-n", "-E",
        "resource://devtools/server|devtools/server/",
        "--", ".", ":!devtools/**", ":!testing/**", ":!**/docs/**",
        ":!mobile/shared/modules/geckoview/GeckoViewRemoteDebugger.sys.mjs",
        ":!toolkit/components/backgroundtasks/**",
        ":!tools/@types/generated/**",
    ],
    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
)
if result.returncode not in (0, 1):
    raise SystemExit(result.stderr or "git grep failed during DevTools server reference audit")
if result.stdout.strip():
    raise SystemExit("Unexpected runtime references to DevTools server outside excluded paths:\n" + result.stdout)

build_script = (gecko / "tools/development/build-gecko.sh").read_text()
if "--enable-backgroundtasks" in build_script:
    raise SystemExit("Background tasks are enabled; their DevTools server actor reference must be audited separately")

if source.count('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    DIRS += ["server"]') != 1:
    raise SystemExit("DevTools server is not guarded exactly once for non-uikit builds")
if source.count('"server"') != 1:
    raise SystemExit("Unexpected DevTools server build entry remains")

print("Excluded DevTools server from UIKit builds; other Gecko targets retain it.")
print("External runtime reference scan passed; Android GeckoView and opt-in background-task paths remain separately gated.")
