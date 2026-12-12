#!/usr/bin/env python3
"""Static source/build-graph inventory checks for the pinned iOS Gecko tree."""
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
expected = "33d569888c777e03a147c8318550602589eca55d"
actual = subprocess.check_output(
    ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
).strip()
if actual != expected:
    raise SystemExit(f"Unexpected Gecko revision: {actual}; expected {expected}")

def read(path):
    p = root / path
    if not p.is_file():
        raise SystemExit(f"Missing required Gecko build file: {path}")
    return p.read_text()

build_script = read("../tools/development/build-gecko.sh")
# This script lives in the Reynard checkout, not the Gecko submodule.
# The caller passes the upstream root as argv[1], so resolve it from sibling path.
