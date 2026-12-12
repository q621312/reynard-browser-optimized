#!/usr/bin/env python3
"""Record the exact patched Gecko paths represented by a cached obj directory."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 3:
    raise SystemExit("usage: record-gecko-obj-cache-state.py <gecko-source-dir> <state-file>")

root = Path(sys.argv[1]).resolve()
state_file = Path(sys.argv[2])
revision = subprocess.check_output(
    ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
).strip()
modified = subprocess.check_output(
    ["git", "-C", str(root), "diff", "--name-only", "-z", "HEAD"]
).split(b"\0")
untracked = subprocess.check_output(
    ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"]
).split(b"\0")
paths = sorted({
    os.fsdecode(p) for p in (*modified, *untracked) if p
})
state_file.write_text(json.dumps(
    {"gecko_revision": revision, "paths": paths},
    indent=2,
) + "\n")
print(f"Recorded {len(paths)} patched/untracked Gecko paths for the next cache restore.")
