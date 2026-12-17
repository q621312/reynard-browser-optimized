#!/usr/bin/env python3
"""Guard the iOS Gecko child-process priority overlay."""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
path = root / "overrides/patches/ipc/glue/NSExtensionProcessPriority.mm.patch"
if not path.is_file():
    raise SystemExit(f"Missing process-priority overlay: {path}")
source = path.read_text()

def function_body(name):
    match = re.search(
        rf"\+void NSExtensionProcessPriority::{name}\s*\([^{{]*\)\s*\{{",
        source,
    )
    if not match:
        raise SystemExit(f"Missing {name} implementation in process-priority overlay")
    opening = source.find("{", match.start())
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]
    raise SystemExit(f"Unbalanced {name} implementation")

def added_source(body):
    """Remove unified-diff '+' markers before inspecting added source lines."""
    return "\n".join(
        line[1:] if line.startswith("+") else line
        for line in body.splitlines()
    )

register = added_source(function_body("Register"))
unregister = added_source(function_body("Unregister"))
priority = added_source(function_body("SetProcessPriority"))

checks = [
    ("Register rejects non-positive PIDs before queueing",
     register.lstrip().startswith("if (aPid <= 0) {")),
    ("Unregister rejects non-positive PIDs before queueing",
     unregister.lstrip().startswith("if (aPid <= 0) {")),
    ("Priority updates reject non-positive PIDs before queueing",
     priority.lstrip().startswith("if (aPid <= 0) {")),
    ("Register must finish assertion acquisition before returning",
     "dispatch_sync(ProcessPriorityQueue()" in register),
    ("Unregister must remain ordered on the serial priority queue",
     "dispatch_async(ProcessPriorityQueue()" in unregister),
    ("Priority updates must remain ordered on the serial priority queue",
     "dispatch_async(ProcessPriorityQueue()" in priority),
    ("Foreground transitions must use the same serial queue",
     "dispatch_async(ProcessPriorityQueue()" in source[
         source.find("+static void SetForeground"):source.find("+static bool HasForegroundScene")
     ]),
]
errors = [message for message, passed in checks if not passed]
if errors:
    print("Process-priority overlay validation FAILED:")
    for error in errors:
        print(f" - {error}")
    raise SystemExit(1)
print(f"Process-priority overlay validation passed ({len(checks)} invariants).")
