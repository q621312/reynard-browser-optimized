#!/usr/bin/env python3
"""Static source/build-graph inventory checks for the pinned iOS Gecko tree."""
from pathlib import Path
import subprocess
import sys

upstream = Path(sys.argv[1]).resolve()
gecko = upstream / "engine/firefox"
expected = "33d569888c777e03a147c8318550602589eca55d"
actual = subprocess.check_output(["git", "-C", str(gecko), "rev-parse", "HEAD"], text=True).strip()
if actual != expected:
    raise SystemExit(f"Unexpected Gecko revision: {actual}; expected {expected}")

def read(path):
    p = upstream / path
    if not p.is_file():
        raise SystemExit(f"Missing required upstream source: {path}")
    return p.read_text()

def require(path, *tokens):
    source = read(path)
    for token in tokens:
        if token not in source:
            raise SystemExit(f"Gecko inventory check failed: {token!r} missing from {path}")
    return source

# Confirm the exact build profile used by the upstream script.
build = require("tools/development/build-gecko.sh",
    "--enable-application=mobile/ios", "--target=$TARGET", "--enable-ios-target=13.0",
    "--enable-optimize", "--enable-release", "--enable-rust-simd", "--enable-lto",
    "--disable-debug", "--disable-tests", "--enable-bootstrap")
for forbidden in ("--disable-dom", "--disable-js", "--disable-network"):
    if forbidden in build:
        raise SystemExit(f"Unexpected unsafe build switch: {forbidden}")

# --disable-jemalloc is an optional upstream build-script argument, not part
# of the default iOS profile. Verify it remains opt-in and disabled by default.
jemalloc_default = 'DISABLE_JEMALLOC=false'
jemalloc_gate = 'if [ "$DISABLE_JEMALLOC" = true ]; then'
jemalloc_option = 'echo "ac_add_options --disable-jemalloc"'
if build.count(jemalloc_default) != 1:
    raise SystemExit("jemalloc must remain enabled by default in the upstream build script")
if build.count(jemalloc_gate) != 1 or build.count(jemalloc_option) != 1:
    raise SystemExit("The optional --disable-jemalloc argument is not safely gated")
if build.index(jemalloc_gate) > build.index(jemalloc_option):
    raise SystemExit("The optional jemalloc switch is emitted outside its opt-in gate")

# iOS entry graph.
require("engine/firefox/mobile/ios/moz.build", '"../shared"', '"app"')
require("engine/firefox/mobile/shared/moz.build", '"actors"', '"chrome"', '"components"', '"modules"')

# Protected runtime foundations.
require("engine/firefox/dom/moz.build",
    '"bindings"', '"html"', '"fetch"', '"network"', '"storage"', '"workers"', '"ipc"',
    '"script"', '"websocket"', '"media"')
require("engine/firefox/js/src/moz.build", '"jsapi.h"', '"jit"')
require("engine/firefox/netwerk/moz.build",
    '"base"', '"cookie"', '"dns"', '"socket"', '"cache2"', '"protocol"', '"ipc"')
require("engine/firefox/security/moz.build", '"nss"', '"ssl3"')
require("engine/firefox/xpcom/moz.build",
    '"string"', '"glue"', '"base"', '"io"', '"components"', '"threads"')

# Protected media, hardware decode, compositor and IOSurface paths.
require("engine/firefox/dom/media/moz.build",
    '"platforms"', '"webcodecs"', '"webrtc"', '"webaudio"', '"mediasource"')
require("engine/firefox/dom/media/platforms/moz.build",
    'if CONFIG["MOZ_APPLEMEDIA"]', '"apple/AppleVTDecoder.cpp"',
    '"-framework VideoToolbox"', '"-framework CoreMedia"')
require("engine/firefox/gfx/moz.build",
    '"layers"', '"webrender_bindings"', '"skia"', '"gl"')
require("engine/firefox/gfx/layers/moz.build",
    'in ("cocoa", "uikit")', '"NativeLayerCA.mm"', '"MacIOSurfaceImage.cpp"', '"-framework IOSurface"')

# Remove only GeckoView's Android USB remote-debugger on iOS.
remote_module_build = require("engine/firefox/mobile/shared/modules/geckoview/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":', '"GeckoViewRemoteDebugger.sys.mjs"')
if remote_module_build.index('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":') > remote_module_build.index('"GeckoViewRemoteDebugger.sys.mjs"'):
    raise SystemExit("GeckoView remote debugger module is not guarded for non-uikit builds")
startup = read("engine/firefox/mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs")
guard = 'if (Services.appinfo.widgetToolkit !== "uikit") {'
start = startup.find(guard)
end = startup.find("// Initialize the cookie service early", start)
if start < 0 or end < 0:
    raise SystemExit("GeckoView remote-debugger startup guard is missing or malformed")
block = startup[start:end]
for token in ("GeckoViewRemoteDebugger.sys.mjs", "devtools.debugger.remote-enabled"):
    if token not in block:
        raise SystemExit(f"Remote-debugger startup guard does not cover {token}")

# Reader View's built-in runtime and policy/security core must remain.
extensions = require("engine/firefox/toolkit/components/extensions/moz.build",
    '"Extension.sys.mjs"', '"ExtensionParent.sys.mjs"', '"ExtensionPolicyService.cpp"',
    '"WebExtensionPolicy.cpp"', '"schemas"', '"storage"', '"PExtensions.ipdl"')
if "NativeMessaging.sys.mjs" not in extensions:
    raise SystemExit("Native Messaging entry missing before the iOS-only exclusion patch")

# Distinguish the platform remote component from DevTools' optional remote server.
toolkit_config = require("engine/firefox/toolkit/moz.configure",
    'if toolkit in ("gtk", "windows", "cocoa")', 'set_config("MOZ_HAS_REMOTE", has_remote)')
require("engine/firefox/toolkit/toolkit.mozbuild", '"/devtools"', 'if CONFIG["ENABLE_WEBDRIVER"]')
devtools = require("engine/firefox/devtools/moz.build",
    '"platform"', '"shared"', '"startup"', 'if CONFIG["MOZ_DEVTOOLS"] == "all"')
require("engine/firefox/toolkit/moz.configure", 'default="server"', 'choices=("all", "server")')
server_guard = 'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    DIRS += ["server"]'
if devtools.count(server_guard) != 1:
    raise SystemExit("DevTools server is not excluded exactly once from UIKit builds")
require("engine/firefox/devtools/server/moz.build", '"connectors"', '"socket"', '"actors"')
mobile_modules = require("engine/firefox/mobile/shared/modules/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":', '"dbg-browser-actors.js"')
actor_guard = 'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\\n    MOZ_SRC_FILES += [\\n        "dbg-browser-actors.js",\\n    ]'
if mobile_modules.count(actor_guard) != 1:
    raise SystemExit("Android-only browser actor module is not excluded exactly once from UIKit builds")

# Inventory candidates only; do not treat these directory entries as removal approval.
require("engine/firefox/toolkit/components/moz.build",
    '"aboutmemory"', '"aboutprocesses"', '"downloads"', '"extensions"', '"reader"', '"remote"')

print("Pinned Gecko revision:", actual)
print("iOS arm64 profile: mobile/ios, release+LTO+Rust SIMD, tests/debug disabled.")
print("Protected: DOM/JS/JIT, network/TLS, XPCOM, media/WebCodecs/WebRTC, Apple VideoToolbox, WebRender/NativeLayerCA/IOSurface, Reader View runtime.")
print("Platform remote component and unused DevTools server are excluded on uikit; other targets retain DevTools server.")
print("Toolkit diagnostics and optional DOM/media APIs remain trace candidates only; no modules were removed.")
