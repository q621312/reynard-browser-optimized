#!/usr/bin/env python3
"""Make unchanged Gecko checkout files older than cached build outputs.

GitHub-hosted runners create fresh checkout mtimes. Without normalizing them,
make-based Gecko builds can treat every source file as newer than restored
object files and rebuild far more than the actual source changes require.
Modified tracked files and untracked files retain their fresh mtimes.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("usage: normalize-gecko-source-mtimes.py <gecko-source-dir>")

root = Path(sys.argv[1]).resolve()
if not (root / ".git").exists():
    raise SystemExit(f"Not a Git checkout: {root}")

tracked = subprocess.check_output(
    ["git", "-C", str(root), "ls-files", "-z"]
).split(b"\0")
changed = set(
    subprocess.check_output(
        ["git", "-C", str(root), "diff", "--name-only", "-z", "HEAD"]
    ).split(b"\0")
)

# A fixed old timestamp makes unchanged checkout files older than cached
# object files while preserving fresh mtimes on patched/modified files.
baseline = 946684800  # 2000-01-01T00:00:00Z
normalized = 0
for raw in tracked:
    if not raw or raw in changed:
        continue
    path = root / os.fsdecode(raw)
    if not path.is_file() or path.is_symlink():
        continue
    os.utime(path, (baseline, baseline), follow_symlinks=False)
    normalized += 1

print(f"Normalized {normalized} unchanged tracked Gecko source files.")
print(f"Preserved mtimes for {len(changed) - (1 if b'' in changed else 0)} modified/deleted tracked paths.")
