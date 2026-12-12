#!/usr/bin/env python3
"""Classify GeckoView module build scope and real source consumers; never removes code."""
from pathlib import Path
import re
import sys

gecko = Path(sys.argv[1]).resolve()
upstream = gecko.parent.parent
build_file = gecko / "mobile/shared/modules/geckoview/moz.build"
startup_file = gecko / "mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs"
if not build_file.is_file() or not startup_file.is_file():
    raise SystemExit("Missing GeckoView module inventory inputs")

build_lines = build_file.read_text().splitlines()
startup = startup_file.read_text()
entries = {}
for index, line in enumerate(build_lines):
    match = re.fullmatch(r'\s*"([A-Za-z0-9_.-]+\.sys\.mjs)",\s*', line)
    if not match:
        continue
    filename = match.group(1)
    active_non_uikit = False
    for prior in range(index + 1):
        candidate = build_lines[prior]
        if candidate.startswith('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":'):
            active_non_uikit = True
        elif candidate and not candidate[0].isspace() and not candidate.lstrip().startswith("#"):
            active_non_uikit = False
    entries.setdefault(filename, []).append("non-uikit-only" if active_non_uikit else "unconditional")

if not entries:
    raise SystemExit("No GeckoView JS modules found in moz.build")

def source_files(root, suffixes):
    if not root.is_dir():
        return []
    return [p for p in root.rglob("*") if p.is_file() and p.suffix in suffixes]

android_files = source_files(gecko / "mobile/android", {".java", ".kt", ".js", ".mjs"})
ios_files = source_files(upstream / "browser", {".swift"}) + source_files(gecko / "mobile/ios", {".swift"})
shared_files = source_files(gecko / "mobile/shared", {".js", ".mjs", ".jsm"})
# GeckoView modules can be loaded from outside mobile/shared through resource://
# URLs or dynamic module getters. Scan the major Gecko JS consumer trees too.
external_js_files = []
for root in ("browser", "dom", "remote", "toolkit"):
    external_js_files.extend(source_files(gecko / root, {".js", ".mjs", ".jsm"}))
external_js_files = sorted(set(external_js_files))

def references(files, needles, excluded=()):
    found = []
    for path in files:
        if path in excluded:
            continue
        try:
            content = path.read_text(errors="replace")
        except OSError:
            continue
        if any(needle in content for needle in needles):
            root = gecko if gecko in path.parents else upstream
            found.append(path.relative_to(root).as_posix())
    return sorted(found)

print(f"GeckoView module inventory: {len(entries)} unique modules; {sum(map(len, entries.values()))} build entries")
print(f"Android source files scanned: {len(android_files)}; iOS Swift files scanned: {len(ios_files)}; shared JS files scanned: {len(shared_files)}; external Gecko JS files scanned: {len(external_js_files)}")
print("Classification: build scope + startup registration + external source references; no deletion is authorized.")
for filename in sorted(entries):
    stem = filename.removesuffix(".sys.mjs")
    module_path = gecko / "mobile/shared/modules/geckoview" / filename
    needles = (filename, stem)
    android_refs = references(android_files, needles, (module_path,))
    ios_refs = references(ios_files, needles)
    shared_refs = references(
        shared_files, needles,
        (module_path, startup_file),
    )
    external_refs = references(external_js_files, needles, (module_path, startup_file))
    startup_getter = bool(re.search(
        r'GeckoViewUtils\.addLazyGetter\(this,\s*["\']' + re.escape(stem) + r'["\']',
        startup,
    ))
    test_refs = [p for p in android_refs if re.search(r'(^|/)(test|tests|androidTest)(/|$)', p, re.I)]
    runtime_refs = [p for p in android_refs if p not in test_refs]
    if len(entries[filename]) > 1:
        raise SystemExit(f"Duplicate GeckoView build entries: {filename}: {entries[filename]}")
    print(
        f"- {filename}: build={entries[filename][0]}; "
        f"startup_lazy_getter={startup_getter}; "
        f"Android_runtime={len(runtime_refs)}; Android_test={len(test_refs)}; "
        f"iOS_Swift={len(ios_refs)}; shared_JS_external={len(shared_refs)}; "
        f"Gecko_JS_external={len(external_refs)}"
    )
    for label, refs in (
        ("Android runtime", runtime_refs),
        ("Android test", test_refs),
        ("iOS Swift", ios_refs),
        ("shared JS", shared_refs),
        ("Gecko JS external", external_refs),
    ):
        for item in refs[:4]:
            print(f"    {label}: {item}")

print("Important: textual references are leads, not proof; inspect imports, message registration, and runtime call paths before trimming.")
