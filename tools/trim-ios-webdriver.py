#!/usr/bin/env python3
"""Disable WebDriver/Marionette on UIKit and omit their sole GeckoView test shim."""
from pathlib import Path
import re
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: trim-ios-webdriver.py REYNARD_SOURCE_ROOT")

upstream = Path(sys.argv[1]).resolve()
gecko = upstream / "engine/firefox"


def read(path):
    target = upstream / path
    if not target.is_file():
        raise SystemExit(f"Missing required source: {path}")
    return target.read_text()


# The pinned Gecko configure option disables both the Remote Agent and
# Marionette build directories. Verify the option and its build-graph use
# before changing the generated mozconfig.
configure = read("engine/firefox/toolkit/moz.configure")
if 'option(\n    "--disable-webdriver",' not in configure:
    raise SystemExit("Pinned Gecko does not expose the expected --disable-webdriver option")
if 'set_config("ENABLE_WEBDRIVER", webdriver)' not in configure:
    raise SystemExit("ENABLE_WEBDRIVER configure output changed")

toolkit_build = read("engine/firefox/toolkit/toolkit.mozbuild")
remote_guard = re.compile(
    r'if CONFIG\["ENABLE_WEBDRIVER"\]:\s+DIRS \+= \[\s+"/remote",\s+"/testing/firefox-ui",\s+"/testing/marionette",',
    re.MULTILINE,
)
if len(remote_guard.findall(toolkit_build)) != 1:
    raise SystemExit("Expected one ENABLE_WEBDRIVER guard for Remote Agent and Marionette")

build_script_path = upstream / "tools/development/build-gecko.sh"
if not build_script_path.is_file():
    raise SystemExit("Missing upstream tools/development/build-gecko.sh")
build_script = build_script_path.read_text()
anchor = 'echo "ac_add_options --disable-tests"\n'
flag = 'echo "ac_add_options --disable-webdriver"\n'
if build_script.count(anchor) != 1:
    if build_script.count(flag) == 1 and anchor not in build_script:
        pass
    else:
        raise SystemExit("Could not uniquely locate the iOS mozconfig --disable-tests anchor")
else:
    if flag in build_script:
        raise SystemExit("Duplicate --disable-webdriver option in Gecko build script")
    build_script = build_script.replace(anchor, anchor + flag, 1)
    build_script_path.write_text(build_script)

if build_script.count(flag) != 1:
    raise SystemExit("Gecko build script does not emit exactly one --disable-webdriver option")

# GeckoViewTestUtils is referenced by the Remote Agent's MobileTabBrowser shim
# only. With WebDriver disabled, that entire remote/ subtree is absent from
# the UIKit build graph, so do not package this helper on iOS.
module_build_path = gecko / "mobile/shared/modules/geckoview/moz.build"
module_build = module_build_path.read_text()
unconditional = '    "GeckoViewTestUtils.sys.mjs",\n'
guarded = (
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n'
    '    EXTRA_JS_MODULES += [\n'
    '        "GeckoViewTestUtils.sys.mjs",\n'
    '    ]\n'
)
if module_build.count(unconditional) == 1 and guarded not in module_build:
    module_build = module_build.replace(unconditional, "", 1)
    marker = 'XPCSHELL_TESTS_MANIFESTS += ['
    if module_build.count(marker) != 1:
        raise SystemExit("Could not uniquely locate GeckoView module test-manifest boundary")
    module_build = module_build.replace(marker, guarded + "\n" + marker, 1)
    module_build_path.write_text(module_build)
elif module_build.count(unconditional) == 0 and module_build.count(guarded) == 1:
    pass
else:
    raise SystemExit("GeckoViewTestUtils build entry is neither pristine nor already safely guarded")

if not (gecko / "mobile/shared/modules/geckoview/GeckoViewTestUtils.sys.mjs").is_file():
    raise SystemExit("GeckoViewTestUtils source disappeared; expected to retain it for non-UIKit targets")

mobile_tab_browser = gecko / "remote/shared/MobileTabBrowser.sys.mjs"
if not mobile_tab_browser.is_file():
    raise SystemExit("Remote Agent GeckoView shim source is missing unexpectedly")
if 'GeckoViewTabUtil: "resource://gre/modules/GeckoViewTestUtils.sys.mjs"' not in mobile_tab_browser.read_text():
    raise SystemExit("Remote Agent's only known GeckoViewTestUtils consumer changed")

# Fail closed if another non-test runtime consumer appears outside remote/.
scan_roots = ("browser", "dom", "mobile", "toolkit", "remote")
test_parts = {"test", "tests", "xpcshell", "mochitest", "androidTest"}
references = []
for root_name in scan_roots:
    root = gecko / root_name
    if not root.is_dir():
        continue
    for source in root.rglob("*"):
        if not source.is_file() or source.suffix not in {".js", ".mjs", ".jsm", ".swift", ".java", ".kt"}:
            continue
        if source == mobile_tab_browser or source == upstream / "engine/firefox/mobile/shared/modules/geckoview/GeckoViewTestUtils.sys.mjs":
            continue
        if any(part in test_parts for part in source.parts):
            continue
        try:
            text = source.read_text(errors="replace")
        except OSError:
            continue
        if "GeckoViewTestUtils.sys.mjs" in text or "GeckoViewTabUtil" in text:
            references.append(source.relative_to(gecko).as_posix())

if references:
    raise SystemExit(
        "Unexpected GeckoViewTestUtils runtime consumers outside the WebDriver shim: "
        + ", ".join(references[:20])
    )

# Firefox browser/components/remotecontrol is also dedicated to the
# WebDriver/Remote Agent feature. Keep it for desktop/Android targets, but do
# not build or package its banner/server modules in the UIKit browser.
browser_components_build = upstream / "engine/firefox/browser/components/moz.build"
if not browser_components_build.is_file():
    raise SystemExit("Missing browser/components/moz.build")
components_source = browser_components_build.read_text()
remotecontrol_entry = '    "remotecontrol",\n'
remotecontrol_guard = (
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n'
    '    DIRS += ["remotecontrol"]\n'
)
if components_source.count(remotecontrol_entry) == 1 and remotecontrol_guard not in components_source:
    components_source = components_source.replace(remotecontrol_entry, "", 1)
    components_source += "\n" + remotecontrol_guard
    browser_components_build.write_text(components_source)
elif components_source.count(remotecontrol_entry) == 0 and components_source.count(remotecontrol_guard) == 1:
    pass
else:
    raise SystemExit("remotecontrol directory entry is neither pristine nor safely UIKit-guarded")

if components_source.count(remotecontrol_guard) != 1:
    raise SystemExit("remotecontrol directory is not excluded exactly once from UIKit")

browser_glue = upstream / "engine/firefox/browser/components/BrowserGlue.sys.mjs"
if not browser_glue.is_file():
    raise SystemExit("Missing BrowserGlue.sys.mjs")
glue = browser_glue.read_text()
webdriver_block = glue.find("if (AppConstants.ENABLE_WEBDRIVER) {")
remote_banner_ref = glue.find('RemoteControlBanner:\n      "moz-src:///browser/components/remotecontrol/RemoteControlBanner.sys.mjs"')
webdriver_block_end = glue.find("} else {", webdriver_block)
if webdriver_block < 0 or remote_banner_ref < webdriver_block or webdriver_block_end < remote_banner_ref:
    raise SystemExit("RemoteControlBanner import is no longer confined to ENABLE_WEBDRIVER")

# No other production Gecko source may load the removed remotecontrol modules.
external_refs = []
for root_name in ("browser", "dom", "mobile", "toolkit", "remote"):
    root = gecko / root_name
    if not root.is_dir():
        continue
    for source in root.rglob("*"):
        if not source.is_file() or source.suffix not in {".js", ".mjs", ".jsm", ".swift", ".java", ".kt"}:
            continue
        if source.is_relative_to(gecko / "browser/components/remotecontrol"):
            continue
        # BrowserGlue's sole reference was verified above to be compile-time
        # guarded by ENABLE_WEBDRIVER, which is false in the UIKit profile.
        if source == browser_glue:
            continue
        if any(part in test_parts for part in source.parts):
            continue
        try:
            text = source.read_text(errors="replace")
        except OSError:
            continue
        if "browser/components/remotecontrol/" in text or "RemoteControlBanner" in text or "RemoteControlServers" in text:
            external_refs.append(source.relative_to(gecko).as_posix())
if external_refs:
    raise SystemExit("Unexpected remotecontrol runtime consumers outside its directory: " + ", ".join(external_refs[:20]))

print("UIKit Gecko build passes --disable-webdriver; Remote Agent and Marionette are not built.")
print("The browser/components/remotecontrol subtree is also excluded from UIKit; non-UIKit targets retain it.")
print("GeckoViewTestUtils is retained for non-UIKit targets and excluded from the UIKit package.")
print("Verified the Remote Agent shim is the only non-test GeckoViewTestUtils runtime consumer.")
