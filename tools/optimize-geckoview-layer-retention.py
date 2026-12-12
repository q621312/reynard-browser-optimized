#!/usr/bin/env python3
"""Avoid retaining inactive GeckoView compositor layers on UIKit only."""
from pathlib import Path
import sys

gecko = Path(sys.argv[1]).resolve()
target = gecko / "mobile/shared/chrome/geckoview/geckoview.js"
if not target.is_file():
    raise SystemExit(f"Missing GeckoView source: {target}")

source = target.read_text()
original = """    // By default all layers are discarded when a browser is set to inactive.
    // GeckoView by default sets browsers to inactive every time they're not
    // visible. To avoid flickering when changing tabs, we preserve layers for
    // all loaded tabs.
    browser.preserveLayers(true);
"""
replacement = """    // Android preserves layers for loaded tabs to avoid flicker when
    // changing tabs. On UIKit, allow inactive tabs to discard compositor
    // layers so they do not retain unnecessary GPU surfaces.
    if (Services.appinfo.widgetToolkit !== "uikit") {
      browser.preserveLayers(true);
    }
"""
count = source.count(original)
if count != 1:
    raise SystemExit("Expected exactly one upstream preserveLayers block; "
                     f"found {count}. Refusing a fuzzy source edit.")
source = source.replace(original, replacement, 1)
if source.count("browser.preserveLayers(true);") != 1:
    raise SystemExit("Expected one guarded preserveLayers call after patch")
target.write_text(source)
print("UIKit GeckoView tabs may discard inactive compositor layers; Android behavior is unchanged.")
