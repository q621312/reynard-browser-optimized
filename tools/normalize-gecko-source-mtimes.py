#!/usr/bin/env python3
"""Keep restored Gecko objects incremental without reusing stale patched objects.

Fresh checkout mtimes are normalized only for paths unchanged both now and in
the source state that produced the restored object directory. Paths modified
in either state retain fresh mtimes so changed or reverted patches rebuild.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("usage: normalize-gecko-source-mtimes.py <gecko-source-dir>")

root = Path(sys.argv[1]).resolve()
if not (root / ".git").exists():
    raise SystemExit(f"Not a Git checkout: {root}")

workspace = Path(os.environ.get("GITHUB_WORKSPACE", Path.cwd()))
state_file = workspace / "gecko-obj-cache-state.json"
previous_paths: set[str] = set()
if state_file.is_file():
    previous = json.loads(state_file.read_text())
    previous_paths = set(previous.get("paths", []))
    if previous.get("gecko_revision") != subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip():
        raise SystemExit("Restored Gecko object state has a different Gecko revision")

tracked = subprocess.check_output(
    ["git", "-C", str(root), "ls-files", "-z"]
).split(b"\0")
modified = {
    os.fsdecode(p) for p in subprocess.check_output(
        ["git", "-C", str(root), "diff", "--name-only", "-z", "HEAD"]
    ).split(b"\0") if p
}
untracked = {
    os.fsdecode(p) for p in subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"]
    ).split(b"\0") if p
}
protected = previous_paths | modified | untracked

baseline = 946684800  # 2000-01-01T00:00:00Z
normalized = 0
for raw in tracked:
    if not raw:
        continue
    rel = os.fsdecode(raw)
    if rel in protected:
        continue
    path = root / rel
    if not path.is_file() or path.is_symlink():
        continue
    os.utime(path, (baseline, baseline), follow_symlinks=False)
    normalized += 1

print(f"Normalized {normalized} unchanged Gecko source files.")
print(f"Preserved fresh mtimes for {len(protected)} current/previous changed paths.")
