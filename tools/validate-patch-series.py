#!/usr/bin/env python3
"""Fail-fast syntax and hunk-integrity checks for the private Gecko patch catalog."""
from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1] / "overrides" / "patches"
if not root.is_dir():
    raise SystemExit(f"Patch catalog not found: {root}")

errors = []
files = sorted(root.rglob("*.patch"))
if not files:
    raise SystemExit(f"No patch files found under {root}")

hunk_re = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
for path in files:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].startswith("diff --git "):
        errors.append(f"{path.relative_to(root)}: missing diff --git header")
        continue

    previous_old = previous_new = -1
    i = 0
    while i < len(lines):
        if lines[i].startswith("diff --git "):
            previous_old = previous_new = -1
            i += 1
            continue
        if not lines[i].startswith("@@ "):
            i += 1
            continue
        match = hunk_re.match(lines[i])
        if not match:
            errors.append(f"{path.relative_to(root)}:{i + 1}: malformed hunk header")
            i += 1
            continue

        old_start = int(match.group(1))
        old_count = int(match.group(2) or 1)
        new_start = int(match.group(3))
        new_count = int(match.group(4) or 1)
        if old_start < previous_old or new_start < previous_new:
            errors.append(f"{path.relative_to(root)}:{i + 1}: hunks are out of order")
        previous_old, previous_new = old_start, new_start

        old_seen = new_seen = 0
        j = i + 1
        while j < len(lines) and not lines[j].startswith("@@ ") and not lines[j].startswith("diff --git "):
            line = lines[j]
            if line.startswith(" "):
                old_seen += 1
                new_seen += 1
            elif line.startswith("-"):
                old_seen += 1
            elif line.startswith("+"):
                new_seen += 1
            elif line.startswith("\\"):
                pass
            else:
                errors.append(f"{path.relative_to(root)}:{j + 1}: invalid hunk body line")
            j += 1

        if (old_seen, new_seen) != (old_count, new_count):
            errors.append(
                f"{path.relative_to(root)}:{i + 1}: hunk declares "
                f"{old_count}/{new_count}, contains {old_seen}/{new_seen}"
            )
        i = j

    parsed = subprocess.run(
        ["git", "apply", "--numstat", str(path)],
        text=True, capture_output=True
    )
    if parsed.returncode:
        errors.append(
            f"{path.relative_to(root)}: git apply parser rejected patch: "
            f"{(parsed.stderr or parsed.stdout).strip()}"
        )

if errors:
    print("Patch-series preflight FAILED:")
    for error in errors:
        print(f" - {error}")
    raise SystemExit(1)

print(f"Patch-series preflight passed: {len(files)} patch files.")
