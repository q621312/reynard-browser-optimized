#!/usr/bin/env python3
"""Inventory Gecko moz.build directory declarations without executing build files.

This is an audit-only tool. It deliberately does not edit moz.build files or
remove directories: moz.build is executable Python with conditional and
configuration-dependent semantics, so a static inventory is not proof that a
directory is unused.
"""
from __future__ import annotations

import ast
import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path

DIRECTORY_VARIABLES = {
    "DIRS": "production",
    "PARALLEL_DIRS": "production",
    "TEST_DIRS": "test",
    "TEST_TOOL_DIRS": "test",
}
MANIFEST_VARIABLES = {
    "TESTING_JS_MODULES",
    "XPCSHELL_TESTS_MANIFESTS",
    "MOCHITEST_MANIFESTS",
    "BROWSER_CHROME_MANIFESTS",
    "MOZILLA_TESTS",
    "JSTESTS_MANIFESTS",
}
ASSIGNMENT = re.compile(
    r"^\s*(" + "|".join(sorted(DIRECTORY_VARIABLES | {x: "manifest" for x in MANIFEST_VARIABLES}, key=len, reverse=True)) +
    r")\s*(?:\+?=)\s*\[",
    re.MULTILINE,
)


def extract_list(source: str, opening: int) -> tuple[str | None, int]:
    """Return one balanced list literal, ignoring brackets inside strings/comments."""
    depth = 0
    quote = None
    triple = False
    escaped = False
    in_comment = False
    for index in range(opening, len(source)):
        char = source[index]
        nxt = source[index:index + 3]
        if in_comment:
            if char == "\n":
                in_comment = False
            continue
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif triple and nxt == quote * 3:
                quote = None
                triple = False
            elif not triple and char == quote:
                quote = None
            continue
        if char == "#":
            in_comment = True
        elif char in ("'", '"'):
            if nxt == char * 3:
                quote = char
                triple = True
            else:
                quote = char
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1], index + 1
    return None, len(source)


def string_entries(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        result: list[str] = []
        for item in value:
            if isinstance(item, str):
                result.append(item)
        return result
    return []


def scan_build_file(path: Path, root: Path) -> tuple[list[dict], list[dict]]:
    source = path.read_text(encoding="utf-8", errors="replace")
    declarations: list[dict] = []
    unresolved: list[dict] = []
    for match in ASSIGNMENT.finditer(source):
        variable = match.group(1)
        opening = source.find("[", match.start(), match.end())
        literal, end = extract_list(source, opening)
        relative = path.relative_to(root).as_posix()
        line = source.count("\n", 0, match.start()) + 1
        if literal is None:
            unresolved.append({"file": relative, "line": line, "variable": variable, "reason": "unclosed list"})
            continue
        try:
            value = ast.literal_eval(literal)
        except (SyntaxError, ValueError):
            unresolved.append({"file": relative, "line": line, "variable": variable, "reason": "dynamic/non-literal list"})
            continue
        entries = string_entries(value)
        declarations.append({
            "file": relative,
            "line": line,
            "variable": variable,
            "kind": DIRECTORY_VARIABLES.get(variable, "manifest"),
            "entries": entries,
        })
    return declarations, unresolved


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("gecko_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.gecko_root.resolve()
    if not (root / "moz.build").is_file():
        raise SystemExit(f"Not a Gecko source root (missing moz.build): {root}")

    build_files = sorted(root.rglob("moz.build"))
    configure_files = sorted(root.rglob("moz.configure"))
    declarations: list[dict] = []
    unresolved: list[dict] = []
    for path in build_files:
        found, unknown = scan_build_file(path, root)
        declarations.extend(found)
        unresolved.extend(unknown)

    production_refs: dict[str, set[str]] = defaultdict(set)
    test_refs: dict[str, set[str]] = defaultdict(set)
    manifest_counts: Counter[str] = Counter()
    for item in declarations:
        for entry in item["entries"]:
            if item["kind"] == "production":
                production_refs[entry].add(item["file"])
            elif item["kind"] == "test":
                test_refs[entry].add(item["file"])
            else:
                manifest_counts[entry] += 1

    test_only = sorted(set(test_refs) - set(production_refs))
    duplicate_prod = sorted(name for name, refs in production_refs.items() if len(refs) > 1)
    lines = [
        "# Gecko build declaration inventory",
        "",
        f"- Source root: `{root}`",
        f"- `moz.build` files scanned: {len(build_files)}",
        f"- `moz.configure` files found: {len(configure_files)}",
        f"- Static directory declarations: {len(declarations)}",
        f"- Dynamic/unparsed list declarations: {len(unresolved)}",
        "",
        "> Audit only. This report does not prove that any directory is removable. "
        "moz.build is executable and conditional; validate the full configured build graph "
        "before changing module inclusion.",
        "",
        "## Summary",
        "",
        f"- Unique production directory names: {len(production_refs)}",
        f"- Unique test-only directory names: {len(test_only)}",
        f"- Manifest declarations: {sum(manifest_counts.values())}",
        f"- Production directory names declared from multiple files: {len(duplicate_prod)}",
        "",
        "## Test-only directory declarations (investigation candidates, not removal recommendations)",
        "",
    ]
    if test_only:
        for name in test_only:
            owners = ", ".join(sorted(test_refs[name]))
            lines.append(f"- `{name}` — declared by: {owners}")
    else:
        lines.append("- None found by the static parser.")
    lines.extend(["", "## Production directory declarations", ""])
    for item in declarations:
        if item["kind"] != "production":
            continue
        entries = ", ".join(f"`{entry}`" for entry in item["entries"]) or "(no literal string entries)"
        lines.append(f"- `{item['file']}:{item['line']}` — `{item['variable']}`: {entries}")
    lines.extend(["", "## Dynamic declarations requiring manual/configured evaluation", ""])
    if unresolved:
        for item in unresolved:
            lines.append(f"- `{item['file']}:{item['line']}` — `{item['variable']}`: {item['reason']}")
    else:
        lines.append("- None found by this parser.")
    lines.extend([
        "",
        "## Removal gate",
        "",
        "A candidate can be removed only after all of the following are demonstrated:",
        "1. It is absent from the configured production graph for every supported iOS 15/16 target.",
        "2. No retained component references its libraries, generated files, manifests, or runtime services.",
        "3. The feature is outside the browser's retained feature set, with an explicit user-visible feature check.",
        "4. The change has a reversible patch and source-level regression checks.",
        "5. The full iOS build matrix and runtime feature checks pass before release.",
        "",
    ])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines), encoding="utf-8")
    print(f"Scanned {len(build_files)} moz.build files; wrote {args.output}")
    print(f"Production dirs: {len(production_refs)}; test-only names: {len(test_only)}; unresolved lists: {len(unresolved)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
