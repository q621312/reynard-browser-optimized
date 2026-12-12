#!/usr/bin/env python3
"""Inventory GeckoView JS modules and platform consumers; never removes code."""
from pathlib import Path
import re
import sys

gecko = Path(sys.argv[1]).resolve()
upstream = gecko.parent.parent
build_file = gecko / "mobile/shared/modules/geckoview/moz.build"
startup_file = gecko / "mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs"
if not build_file.is_file() or not startup_file.is_file():
    raise SystemExit("Missing GeckoView module inventory inputs")

build = build_file.read_text()
startup = startup_file.read_text()
modules = sorted(set(re.findall(r'"([A-Za-z0-9_.-]+\\.sys\\.mjs)"', build)))
if not modules:
    raise SystemExit("No GeckoView JS modules found in moz.build")

def source_files(root, suffixes):
    if not root.is_dir():
        return []
    return [p for p in root.rglob("*") if p.is_file() and p.suffix in suffixes]

android_files = source_files(gecko / "mobile/android", {".java", ".kt", ".js", ".mjs"})
ios_files = source_files(upstream / "browser", {".swift"}) + source_files(gecko / "mobile/ios", {".swift"})
shared_files = source_files(gecko / "mobile/shared", {".js", ".mjs"})

def consumers(files, needles):
    found = []
    for path in files:
        try:
            content = path.read_text(errors="replace")
        except OSError:
            continue
        if any(needle in content for needle in needles):
            base = gecko if gecko in path.parents else upstream
            found.append(path.relative_to(base).as_posix())
    return found

candidates = []
for filename in modules:
    stem = filename.removesuffix(".sys.mjs")
    needles = (filename, stem)
    android = consumers(android_files, needles)
    ios = consumers(ios_files, needles)
    shared = consumers(shared_files, needles)
    getter = f'addLazyGetter(this, "{stem}"' in startup
    if android and not ios:
        candidates.append((filename, getter, android, shared))

print(f"GeckoView module inventory: {len(modules)} build entries")
print(f"Android source files scanned: {len(android_files)}; iOS Swift files scanned: {len(ios_files)}; shared JS files scanned: {len(shared_files)}")
print("Potential Android-only candidates (inventory only; no deletion authorized):")
for filename, getter, android, shared in candidates:
    print(f"- {filename}: startup_lazy_getter={getter}; Android consumers={len(android)}; shared JS mentions={len(shared)}")
    for path in android[:5]:
        print(f"    Android: {path}")
    for path in shared[:5]:
        print(f"    Shared: {path}")
print("Candidate list is evidence for manual dependency review, not proof of safe removal.")
