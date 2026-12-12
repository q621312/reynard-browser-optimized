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

# The mobile browser actor module is Android/Fennec-only. It is otherwise
# compiled into the shared GeckoView module list even for UIKit builds.
mobile_build = gecko / "mobile/shared/modules/moz.build"
mobile_source = mobile_build.read_text()
mobile_old = '''MOZ_SRC_FILES += [
    "dbg-browser-actors.js",
]
'''
mobile_new = '''if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":
    MOZ_SRC_FILES += [
        "dbg-browser-actors.js",
    ]
'''
if mobile_source.count(mobile_old) != 1:
    raise SystemExit("Expected exactly one unconditional dbg-browser-actors.js entry")
mobile_source = mobile_source.replace(mobile_old, mobile_new)
mobile_build.write_text(mobile_source)

# Verify the Android-only actor is excluded from UIKit before excluding its
# source file from the cross-tree runtime-import scan.
if mobile_source.count('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    MOZ_SRC_FILES += [\n        "dbg-browser-actors.js",\n    ]') != 1:
    raise SystemExit("Android browser actors are not guarded exactly once for non-uikit builds")

# Scan source/runtime references, excluding known non-runtime metadata, tests,
# a JSDoc-only type import, a comment-only copy notice, and the Android-only
# actor module whose build entry was verified above.
result = subprocess.run(
    [
        "git", "-C", str(gecko), "grep", "-n", "-E",
        "resource://devtools/server|devtools/server/",
        "--", ".",
        ":!.git-blame-ignore-revs", ":!.hg-annotate-ignore-revs", ":!.prettierignore",
        ":!eslint-*.config.mjs", ":!browser/components/extensions/test/**",
        ":!layout/inspector/tests/**", ":!taskcluster/**", ":!tools/ts/**",
        ":!remote/server/WebSocketHandshake.sys.mjs",
        ":!toolkit/components/extensions/ExtensionParent.sys.mjs",
        ":!mobile/shared/modules/dbg-browser-actors.js",
        ":!devtools/**", ":!testing/**", ":!**/docs/**",
        ":!mobile/shared/modules/geckoview/GeckoViewRemoteDebugger.sys.mjs",
        ":!toolkit/components/backgroundtasks/**", ":!tools/@types/generated/**",
    ],
    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
)
if result.returncode not in (0, 1):
    raise SystemExit(result.stderr or "git grep failed during DevTools server reference audit")
if result.stdout.strip():
    raise SystemExit("Unexpected runtime references to DevTools server outside excluded paths:\n" + result.stdout)

build_script_path = gecko.parent.parent / "tools/development/build-gecko.sh"
if not build_script_path.is_file():
    raise SystemExit(f"Missing Reynard iOS build script: {build_script_path}")
build_script = build_script_path.read_text()
if "--enable-backgroundtasks" in build_script:
    raise SystemExit("Background tasks are enabled; their DevTools server actor reference must be audited separately")

if source.count('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    DIRS += ["server"]') != 1:
    raise SystemExit("DevTools server is not guarded exactly once for non-uikit builds")
if source.count('"server"') != 1:
    raise SystemExit("Unexpected DevTools server build entry remains")

print("Excluded DevTools server and Android browser actors from UIKit builds; other Gecko targets retain them.")
print("External runtime reference scan passed after validating Android-only and non-runtime references.")
