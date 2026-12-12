#!/usr/bin/env python3
"""Keep GeckoView's test-only helper out of production UIKit builds."""
from pathlib import Path
import subprocess
import sys

gecko = Path(sys.argv[1]).resolve()
build_file = gecko / "mobile/shared/modules/geckoview/moz.build"
source = build_file.read_text()
entry = '    "GeckoViewTestUtils.sys.mjs",\n'
if source.count(entry) != 1:
    raise SystemExit(
        "Expected exactly one unconditional GeckoViewTestUtils build entry; "
        f"found {source.count(entry)}"
    )
source = source.replace(entry, "", 1)
source = source.rstrip() + (
    '\n\n# This helper is only imported by GeckoView tests. Do not package it in\n'
    '# the production iOS browser, which is built with --disable-tests.\n'
    'if CONFIG["ENABLE_TESTS"]:\n'
    '    EXTRA_JS_MODULES += ["GeckoViewTestUtils.sys.mjs"]\n'
)
build_file.write_text(source)

# Verify there are no production imports of the test helper. Test directories
# and the helper's own implementation are excluded; unexpected runtime imports
# fail closed instead of silently shipping a missing module.
result = subprocess.run(
    [
        "git", "-C", str(gecko), "grep", "-n", "-E",
        "resource://gre/modules/GeckoViewTestUtils\\.sys\\.mjs",
        "--", ".",
        ":!mobile/shared/modules/geckoview/GeckoViewTestUtils.sys.mjs",
        ":!**/test/**", ":!**/tests/**", ":!**/*test*",
        ":!**/docs/**",
    ],
    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
)
if result.returncode not in (0, 1):
    raise SystemExit(result.stderr or "git grep failed during test-helper import audit")
if result.stdout.strip():
    raise SystemExit(
        "GeckoView test helper has non-test runtime imports; refusing to trim:\\n"
        + result.stdout
    )

if source.count('if CONFIG["ENABLE_TESTS"]:\\n    EXTRA_JS_MODULES += ["GeckoViewTestUtils.sys.mjs"]') != 1:
    raise SystemExit("GeckoView test helper is not guarded by ENABLE_TESTS exactly once")
if source.count('"GeckoViewTestUtils.sys.mjs"') != 1:
    raise SystemExit("GeckoView test helper build entry is missing or duplicated")
if not (gecko / "mobile/shared/modules/geckoview/GeckoViewTestUtils.sys.mjs").is_file():
    raise SystemExit("GeckoView test helper source was deleted")
print("GeckoViewTestUtils is built only when ENABLE_TESTS is true; source and test coverage remain.")
