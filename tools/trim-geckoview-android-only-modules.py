#!/usr/bin/env python3
"""Keep Android-only GeckoView bridge modules out of UIKit builds."""
from pathlib import Path
import re
import sys

gecko = Path(sys.argv[1]).resolve()
upstream = gecko.parent.parent
build_file = gecko / "mobile/shared/modules/geckoview/moz.build"
startup_file = gecko / "mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs"
actor_build_file = gecko / "mobile/shared/actors/moz.build"

modules = {
    "GeckoViewAIFeatures.sys.mjs": "GeckoViewAIFeatures",
    "GeckoViewIPProtection.sys.mjs": "GeckoViewIPProtection",
    "GeckoViewPageExtractor.sys.mjs": "GeckoViewPageExtractor",
    "GeckoViewTrackingDB.sys.mjs": "GeckoViewTrackingDB",
    "GeckoViewConsole.sys.mjs": "GeckoViewConsole",
    "GeckoViewPushController.sys.mjs": "GeckoViewPushController",
}
events = (
    "GeckoView:AIFeature:",
    "GeckoView:IPProtection:",
    "GeckoView:PageExtractor:",
    "GeckoView:TrackingDB:",
    "geckoview.console.enabled",
    "GeckoView:PushEvent",
    "GeckoView:PushSubscriptionChanged",
)

build = build_file.read_text()
for filename in modules:
    entry = f'    "{filename}",\n'
    if build.count(entry) != 1:
        raise SystemExit(f"Expected one unconditional build entry for {filename}")
    build = build.replace(entry, "")
marker = ']\n\nXPCSHELL_TESTS_MANIFESTS'
conditional = (
    ']\n\n'
    'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n'
    '    EXTRA_JS_MODULES += [\n'
    + "".join(f'        "{filename}",\n' for filename in modules)
    + '    ]\n\nXPCSHELL_TESTS_MANIFESTS'
)
if build.count(marker) != 1:
    raise SystemExit("Could not locate the unique GeckoView EXTRA_JS_MODULES list terminator")
build = build.replace(marker, conditional)
build_file.write_text(build)

actor_build = actor_build_file.read_text()
if actor_build.count('    "GeckoViewPushParent.sys.mjs",\\n') != 1:
    raise SystemExit("Expected one GeckoViewPushParent actor build entry")
actor_build = actor_build.replace('    "GeckoViewPushParent.sys.mjs",\\n', "")
actor_marker = "]\\n\\nMOCHITEST_MANIFESTS"
if actor_build.count(actor_marker) != 1:
    raise SystemExit("Could not locate the unique shared actor build-list terminator")
actor_build = actor_build.replace(actor_marker, "]\n\nif CONFIG[\"MOZ_WIDGET_TOOLKIT\"] != \"uikit\":\n    FINAL_TARGET_FILES.actors += [\n        \"GeckoViewPushParent.sys.mjs\",\n    ]\n\nMOCHITEST_MANIFESTS")
actor_build_file.write_text(actor_build)

startup = startup_file.read_text()
push_actor_marker = '};\\n\\nconst JSWINDOWACTORS = {'
if startup.count(push_actor_marker) != 1:
    raise SystemExit("Could not uniquely locate GeckoView process actor registration")
push_actor_replacement = '};\\n\\nif (Services.appinfo.widgetToolkit === "uikit") {\\n  delete JSPROCESSACTORS.GeckoViewPush;\\n}\\n\\nconst JSWINDOWACTORS = {'
startup = startup.replace(push_actor_marker, push_actor_replacement)

for filename, getter in modules.items():
    pattern = re.compile(
        r'^(?P<indent> +)GeckoViewUtils\.addLazyGetter\(this, "'
        + re.escape(getter)
        + r'", \{\n.*?^(?P=indent)\}\);\n',
        re.MULTILINE | re.DOTALL,
    )
    matches = list(pattern.finditer(startup))
    if len(matches) != 1:
        raise SystemExit(f"Expected one startup lazy getter for {getter}, found {len(matches)}")
    match = matches[0]
    indent = match.group("indent")
    nested = "".join(
        (indent + "  " + line if line.strip() else line)
        for line in match.group(0).splitlines(keepends=True)
    )
    replacement = (
        f'{indent}if (Services.appinfo.widgetToolkit !== "uikit") {{\n'
        + nested
        + f'{indent}}}\n'
    )
    startup = startup[:match.start()] + replacement + startup[match.end():]

# The console preference observer is part of the Android-only native console
# bridge. Keep it paired with the guarded lazy getter above.
console_pref = re.compile(
    r'^(?P<indent> +)GeckoViewUtils\.addLazyPrefObserver\(\n'
    r'(?:(?!^\s*GeckoViewUtils\.addLazyPrefObserver).)*?'
    r'name: "geckoview\.console\.enabled".*?'
    r'^(?P=indent)\);\n',
    re.MULTILINE | re.DOTALL,
)
matches = list(console_pref.finditer(startup))
if len(matches) != 1:
    raise SystemExit(f"Expected one console preference observer, found {len(matches)}")
match = matches[0]
indent = match.group("indent")
nested = "".join(
    (indent + "  " + line if line.strip() else line)
    for line in match.group(0).splitlines(keepends=True)
)
startup = startup[:match.start()] + (
    f'{indent}if (Services.appinfo.widgetToolkit !== "uikit") {{\n'
    + nested
    + f'{indent}}}\n'
) + startup[match.end():]

startup_file.write_text(startup)

# The iOS application must not call these Android-only EventDispatcher APIs.
browser = upstream / "browser"
if not browser.is_dir():
    raise SystemExit(f"Missing Reynard browser source tree: {browser}")
for source in browser.rglob("*.swift"):
    content = source.read_text(errors="replace")
    for event in events:
        if event in content:
            raise SystemExit(f"UIKit app references Android-only bridge {event!r}: {source}")

# Confirm each module is built and registered only for non-UIKit targets.
build = build_file.read_text()
guard = re.compile(r'if CONFIG\["MOZ_WIDGET_TOOLKIT"\] != "uikit":\s+EXTRA_JS_MODULES\s*\+=\s*\[[^\]]*GeckoViewAIFeatures\.sys\.mjs[^\]]*GeckoViewIPProtection\.sys\.mjs[^\]]*GeckoViewPageExtractor\.sys\.mjs[^\]]*GeckoViewTrackingDB\.sys\.mjs[^\]]*GeckoViewConsole\.sys\.mjs[^\]]*GeckoViewPushController\.sys\.mjs[^\]]*\]', re.DOTALL)
if len(guard.findall(build)) != 1:
    raise SystemExit("Android-only GeckoView module build guard is missing or duplicated")
for filename in modules:
    if build.count(f'"{filename}"') != 1:
        raise SystemExit(f"{filename} is missing or duplicated in the conditional build list")
    if not (gecko / "mobile/shared/modules/geckoview" / filename).is_file():
        raise SystemExit(f"Preserved Android module source is unexpectedly missing: {filename}")

startup = startup_file.read_text()
for getter in modules.values():
    token = f'if (Services.appinfo.widgetToolkit !== "uikit") {{'
    position = startup.find(f'GeckoViewUtils.addLazyGetter(this, "{getter}"')
    if position < 0:
        raise SystemExit(f"Missing preserved startup getter: {getter}")
    guard_position = startup.rfind(token, 0, position)
    close_position = startup.find('\n        }', position)
    if guard_position < 0 or close_position < position:
        raise SystemExit(f"{getter} is not enclosed by the UIKit exclusion guard")

print("Excluded six unused Android-only GeckoView bridge modules from UIKit builds.")
print("Android builds retain all six module sources, build entries, and startup registrations.")
print("Verified no iOS Swift caller uses the removed EventDispatcher APIs.")
