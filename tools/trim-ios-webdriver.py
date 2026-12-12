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
        if source == mobile_tab_browser:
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

print("UIKit Gecko build now passes --disable-webdriver; Remote Agent and Marionette are not built.")
print("GeckoViewTestUtils is retained for non-UIKit targets and excluded from the UIKit package.")
print("Verified the Remote Agent shim is the only non-test GeckoViewTestUtils runtime consumer.")
