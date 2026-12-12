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
    "--disable-debug", "--disable-tests", "--disable-webdriver", "--enable-bootstrap")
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
toolkit_build = require("engine/firefox/toolkit/toolkit.mozbuild", '"/devtools"', 'if CONFIG["ENABLE_WEBDRIVER"]', '"/remote"', '"/testing/marionette"')
webdriver_guard = '''if CONFIG["ENABLE_WEBDRIVER"]:
    DIRS += [
        "/remote",
        "/testing/firefox-ui",
        "/testing/marionette",'''
if toolkit_build.count(webdriver_guard) != 1:
    raise SystemExit("Remote Agent and Marionette are not isolated behind one WebDriver build guard")
if build.count('--disable-webdriver') != 1:
    raise SystemExit("iOS Gecko build must emit --disable-webdriver exactly once")
profiler_config = require(
    "engine/firefox/toolkit/moz.configure",
    'option("--disable-gecko-profiler"',
    'set_config("MOZ_GECKO_PROFILER", gecko_profiler)',
    'set_define("MOZ_GECKO_PROFILER", gecko_profiler)',
)
if build.count('--disable-gecko-profiler') != 1:
    raise SystemExit("iOS Gecko build must emit --disable-gecko-profiler exactly once")
if '--disable-webdriver' not in toolkit_config or 'set_config("ENABLE_WEBDRIVER", webdriver)' not in toolkit_config:
    raise SystemExit("Pinned Gecko WebDriver configure option or output changed")
# Browser Remote Control UI/server modules are only imported by BrowserGlue
# inside ENABLE_WEBDRIVER. The UIKit profile disables WebDriver, so omit this
# entire browser/components subtree as well.
browser_components = require(
    "engine/firefox/browser/components/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":',
    'DIRS += ["remotecontrol"]',
)
if browser_components.count('    "remotecontrol",') != 0:
    raise SystemExit("remotecontrol remains in the unconditional browser/components directory list")
browser_glue = require(
    "engine/firefox/browser/components/BrowserGlue.sys.mjs",
    "if (AppConstants.ENABLE_WEBDRIVER) {",
    'RemoteControlBanner:\n      "moz-src:///browser/components/remotecontrol/RemoteControlBanner.sys.mjs"',
)
glue_guard = browser_glue.find("if (AppConstants.ENABLE_WEBDRIVER) {")
glue_ref = browser_glue.find("RemoteControlBanner:")
glue_end = browser_glue.find("} else {", glue_guard)
if glue_guard < 0 or glue_ref < glue_guard or glue_end < glue_ref:
    raise SystemExit("RemoteControlBanner import is not guarded by ENABLE_WEBDRIVER")
remotecontrol_build = require(
    "engine/firefox/browser/components/remotecontrol/moz.build",
    '"RemoteControlBanner.sys.mjs"',
    '"RemoteControlServers.sys.mjs"',
)
devtools = require("engine/firefox/devtools/moz.build",
    '"platform"', '"shared"', '"startup"', 'if CONFIG["MOZ_DEVTOOLS"] == "all"')
require("engine/firefox/toolkit/moz.configure", 'default="server"', 'choices=("all", "server")')
server_guard = 'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    DIRS += ["server"]'
if devtools.count(server_guard) != 1:
    raise SystemExit("DevTools server is not excluded exactly once from UIKit builds")
require("engine/firefox/devtools/server/moz.build", '"connectors"', '"socket"', '"actors"')
mobile_modules = require("engine/firefox/mobile/shared/modules/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":', '"dbg-browser-actors.js"')
actor_guard = """if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":
    MOZ_SRC_FILES += [
        "dbg-browser-actors.js",
    ]"""
if mobile_modules.count(actor_guard) != 1:
    raise SystemExit("Android-only browser actor module is not excluded exactly once from UIKit builds")

# Android-only GeckoView bridge modules must stay out of UIKit, while
# their Android implementations remain intact. Reader View and translation
# support are intentionally preserved.
android_only_modules = (
    "GeckoViewAIFeatures.sys.mjs",
    "GeckoViewIPProtection.sys.mjs",
    "GeckoViewPageExtractor.sys.mjs",
    "GeckoViewTrackingDB.sys.mjs",
    "GeckoViewConsole.sys.mjs",
    "GeckoViewPushController.sys.mjs",
)
gv_modules = require(
    "engine/firefox/mobile/shared/modules/geckoview/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":',
    *[f'"{name}"' for name in android_only_modules],
    '"GeckoViewTranslations.sys.mjs"',
    '"GeckoViewWebExtension.sys.mjs"',
)
import re
android_guard = re.compile(r'if CONFIG\["MOZ_WIDGET_TOOLKIT"\] != "uikit":\s+EXTRA_JS_MODULES\s*\+=\s*\[[^\]]*GeckoViewAIFeatures\.sys\.mjs[^\]]*GeckoViewIPProtection\.sys\.mjs[^\]]*GeckoViewPageExtractor\.sys\.mjs[^\]]*GeckoViewTrackingDB\.sys\.mjs[^\]]*GeckoViewConsole\.sys\.mjs[^\]]*GeckoViewPushController\.sys\.mjs[^\]]*\]', re.DOTALL)
if len(android_guard.findall(gv_modules)) != 1:
    raise SystemExit("Android-only GeckoView modules are not isolated in one UIKit guard")
for name in android_only_modules:
    if gv_modules.count(f'"{name}"') != 1:
        raise SystemExit(f"Android-only GeckoView module entry missing or duplicated: {name}")
    if not (gecko / "mobile/shared/modules/geckoview" / name).is_file():
        raise SystemExit(f"Android implementation source was deleted: {name}")
startup_source = read("engine/firefox/mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs")
for getter, filename in (
    ("GeckoViewAIFeatures", "GeckoViewAIFeatures.sys.mjs"),
    ("GeckoViewIPProtection", "GeckoViewIPProtection.sys.mjs"),
    ("GeckoViewPageExtractor", "GeckoViewPageExtractor.sys.mjs"),
    ("GeckoViewTrackingDB", "GeckoViewTrackingDB.sys.mjs"),
    ("GeckoViewConsole", "GeckoViewConsole.sys.mjs"),
    ("GeckoViewPushController", "GeckoViewPushController.sys.mjs"),
):
    position = startup_source.find(f'GeckoViewUtils.addLazyGetter(this, "{getter}"')
    if position < 0 or startup_source.rfind('if (Services.appinfo.widgetToolkit !== "uikit") {', 0, position) < 0:
        raise SystemExit(f"{getter} startup registration is not guarded for non-uikit builds")
if '"GeckoViewTranslations.sys.mjs"' not in gv_modules or '"GeckoViewWebExtension.sys.mjs"' not in gv_modules:
    raise SystemExit("Required translation or built-in WebExtension runtime was removed")
console_java = require(
    "engine/firefox/mobile/android/geckoview/src/main/java/org/mozilla/geckoview/GeckoRuntimeSettings.java",
    "geckoview.console.enabled",
)
if not console_java:
    raise SystemExit("Android GeckoView console bridge implementation was unexpectedly removed")
storage_module = require(
    "engine/firefox/mobile/shared/modules/geckoview/moz.build",
    '"GeckoViewStorageController.sys.mjs"',
)
storage_startup = read("engine/firefox/mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs")
storage_getter = storage_startup.find('GeckoViewUtils.addLazyGetter(this, "GeckoViewStorageController"')
if storage_module.count('"GeckoViewStorageController.sys.mjs"') != 1 or storage_getter < 0:
    raise SystemExit("Required GeckoViewStorageController module or startup registration is missing")
storage_guard = storage_startup.rfind('if (Services.appinfo.widgetToolkit !== "uikit") {', 0, storage_getter)
storage_guard_close = storage_startup.find("\n        }", storage_guard) if storage_guard >= 0 else -1
if storage_guard < 0 or storage_guard_close < 0:
    raise SystemExit("Could not determine the UIKit exclusion boundary before GeckoViewStorageController")
if storage_guard_close > storage_getter:
    raise SystemExit("GeckoViewStorageController must remain available on UIKit")
ios_storage = require(
    "browser/GeckoView/Controllers/GeckoStorageController.swift",
    "GeckoView:ClearData",
    "GeckoView:ClearHostData",
)
if not ios_storage:
    raise SystemExit("Reynard iOS storage-clear bridge was unexpectedly removed")
console_pref_position = startup_source.find('name: "geckoview.console.enabled"')
if console_pref_position < 0 or startup_source.rfind(
    'if (Services.appinfo.widgetToolkit !== "uikit") {', 0, console_pref_position
) < 0:
    raise SystemExit("Android-only GeckoView console preference observer is not guarded")
browser_source = upstream / "browser"
for source in browser_source.rglob("*.swift"):
    swift = source.read_text(errors="replace")
    for event in ("GeckoView:AIFeature:", "GeckoView:IPProtection:", "GeckoView:PageExtractor:", "GeckoView:TrackingDB:", "geckoview.console.enabled"):
        if event in swift:
            raise SystemExit(f"iOS Swift source unexpectedly uses Android-only bridge {event}: {source}")

# Android WebPush bridge is native-Android-only; do not package or register it on UIKit.
actor_build = require("engine/firefox/mobile/shared/actors/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":',
    '"GeckoViewPushParent.sys.mjs"')
actor_guard = '''if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":
    FINAL_TARGET_FILES.actors += [
        "GeckoViewPushParent.sys.mjs",
    ]'''
if actor_build.count(actor_guard) != 1:
    raise SystemExit("GeckoViewPushParent actor is not excluded exactly once from UIKit builds")
startup_actor = read("engine/firefox/mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs")
if 'if (Services.appinfo.widgetToolkit === "uikit") {\n  delete JSPROCESSACTORS.GeckoViewPush;\n}' not in startup_actor:
    raise SystemExit("GeckoViewPush process actor remains registered on UIKit")
require("engine/firefox/mobile/android/geckoview/src/main/java/org/mozilla/geckoview/WebPushController.java",
    'dispatch("GeckoView:PushEvent"',
    '"GeckoView:PushSubscriptionChanged"')
for event in ("GeckoView:PushEvent", "GeckoView:PushSubscriptionChanged"):
    for source in (upstream / "browser").rglob("*.swift"):
        if event in source.read_text(errors="replace"):
            raise SystemExit(f"iOS Swift source unexpectedly handles Android WebPush bridge {event}: {source}")

# GeckoViewTestUtils has a GeckoView runtime consumer in Remote Protocol's
# MobileTabBrowser shim. Keep it available; its name alone is not proof that it
# is test-only. This guard prevents repeating the unsafe packaging trim.
test_helper = require(
    "engine/firefox/mobile/shared/modules/geckoview/moz.build",
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":',
    '"GeckoViewTestUtils.sys.mjs"',
)
test_helper_guard = '''if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":
    EXTRA_JS_MODULES += [
        "GeckoViewTestUtils.sys.mjs",
    ]'''
if test_helper.count(test_helper_guard) != 1:
    raise SystemExit("GeckoViewTestUtils is not excluded exactly once from UIKit builds")
mobile_tab_browser = require(
    "engine/firefox/remote/shared/MobileTabBrowser.sys.mjs",
    'GeckoViewTabUtil: "resource://gre/modules/GeckoViewTestUtils.sys.mjs"',
    "lazy.GeckoViewTabUtil.createNewTab(uriString)",
)

# On UIKit, do not pin inactive tab compositor layers in memory. Keep the
# browser active-state semantics and Android anti-flicker behavior unchanged.
geckoview_layers = read("engine/firefox/mobile/shared/chrome/geckoview/geckoview.js")
preserve_call = "browser.preserveLayers(true);"
if geckoview_layers.count(preserve_call) != 1:
    raise SystemExit("Expected exactly one GeckoView preserveLayers call")
layer_guard = """    if (Services.appinfo.widgetToolkit !== "uikit") {
      browser.preserveLayers(true);
    }"""
if geckoview_layers.count(layer_guard) != 1:
    raise SystemExit("preserveLayers is not guarded for non-UIKit builds")
if "browser.docShellIsActive = true;" not in geckoview_layers:
    raise SystemExit("GeckoView browser active-state initialization was unexpectedly changed")
if geckoview_layers.index(layer_guard) > geckoview_layers.index("browser.docShellIsActive = true;"): 
    raise SystemExit("Layer-retention guard moved after browser active-state initialization")

# Inventory candidates only; do not treat these directory entries as removal approval.
require("engine/firefox/toolkit/components/moz.build",
    '"aboutmemory"', '"aboutprocesses"', '"downloads"', '"extensions"', '"reader"', '"remote"')

print("Pinned Gecko revision:", actual)
print("iOS arm64 profile: mobile/ios, release+LTO+Rust SIMD, tests/debug disabled.")
print("Protected: DOM/JS/JIT, network/TLS, XPCOM, media/WebCodecs/WebRTC, Apple VideoToolbox, WebRender/NativeLayerCA/IOSurface, Reader View runtime.")
print("WebDriver/Marionette/Remote Agent and GeckoViewTestUtils are excluded from UIKit; other targets retain them.")
print("DevTools server is excluded on uikit; core DOM/JS/JIT, media, storage, and built-in Reader View remain.")
print("Gecko profiler instrumentation is disabled in the UIKit release build.")
print("Toolkit diagnostics and optional DOM/media APIs remain trace candidates only; no modules were removed.")
