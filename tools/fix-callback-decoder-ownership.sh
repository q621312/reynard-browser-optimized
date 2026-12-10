#!/bin/bash
set -euo pipefail

SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"
TARGET="$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp"

python3 - "$TARGET" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
old = "  return new AppleFrameRef(*aSample);"
new = "  return new AppleFrameRef(*aSample, RefPtr<AppleVTDecoder>(this));"
count = source.count(old)
if count != 1:
    raise SystemExit(
        f"Expected exactly one CreateAppleFrameRef factory return to update; found {count}"
    )
path.write_text(source.replace(old, new, 1))
print("Applied exact CreateAppleFrameRef decoder ownership binding.")
PY
