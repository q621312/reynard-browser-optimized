#!/usr/bin/env python3
"""Disable the Gecko profiler in the UIKit release build only."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: trim-ios-gecko-profiler.py REYNARD_SOURCE_ROOT")

upstream = Path(sys.argv[1]).resolve()
configure_path = upstream / "engine/firefox/toolkit/moz.configure"
build_path = upstream / "tools/development/build-gecko.sh"
if not configure_path.is_file() or not build_path.is_file():
    raise SystemExit("Missing pinned Gecko configure or build script")

configure = configure_path.read_text()
option = 'option("--disable-gecko-profiler"'
if configure.count(option) != 1:
    raise SystemExit("Pinned Gecko does not expose exactly one --disable-gecko-profiler option")
for token in (
    'set_config("MOZ_GECKO_PROFILER", gecko_profiler)',
    'set_define("MOZ_GECKO_PROFILER", gecko_profiler)',
):
    if token not in configure:
        raise SystemExit(f"Gecko profiler configure output changed: missing {token}")

build = build_path.read_text()
anchor = 'echo "ac_add_options --disable-webdriver"\n'
flag = 'echo "ac_add_options --disable-gecko-profiler"\n'
if build.count(anchor) != 1:
    if build.count(flag) == 1 and anchor not in build:
        pass
    else:
        raise SystemExit("Could not uniquely locate the iOS --disable-webdriver mozconfig anchor")
else:
    if flag in build:
        raise SystemExit("Duplicate --disable-gecko-profiler option in Gecko build script")
    build = build.replace(anchor, anchor + flag, 1)
    build_path.write_text(build)

if build.count(flag) != 1:
    raise SystemExit("Gecko build script does not emit --disable-gecko-profiler exactly once")

print("UIKit release build disables Gecko profiler instrumentation.")
print("This is a build-time code/feature trim; runtime memory or temperature gains require device measurement.")
