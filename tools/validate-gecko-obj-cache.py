#!/usr/bin/env python3
"""Static and functional safety checks for the cross-runner Gecko obj cache."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
import sys

workspace = Path(sys.argv[1]).resolve()
workflow = (workspace / ".github/workflows/build-trollstore.yml").read_text()
fingerprint = (workspace / "tools/prepare-gecko-obj-cache.sh").read_text()
normalize = (workspace / "tools/normalize-gecko-source-mtimes.py").read_text()
record = (workspace / "tools/record-gecko-obj-cache-state.py").read_text()
build_script = (workspace / "upstream/tools/development/build-gecko.sh").read_text()

required_fingerprint = (
    'git -C "$FIREFOX_DIR" rev-parse HEAD',
    "build_gecko_script_sha256=",
    "mozconfig_sha256=",
    "xcodebuild -version",
    "xcrun --sdk iphoneos --show-sdk-version",
    "clang --version",
    "ld64.lld --version",
    "rustc -Vv",
)
for token in required_fingerprint:
    if token not in fingerprint:
        raise SystemExit(f"Gecko cache fingerprint omits compatibility input: {token}")

mozconfig_options = (
    "--enable-application=mobile/ios",
    "--target=$TARGET",
    "--enable-ios-target=13.0",
    "--enable-optimize",
    "--enable-release",
    "--enable-rust-simd",
    "--enable-lto",
    "--disable-debug",
    "--disable-tests",
    "--enable-bootstrap",
    "--with-ccache=$SCCACHE_BIN",
    "AUTOCLOBBER=1",
)
for option in mozconfig_options:
    if option not in fingerprint or option not in build_script:
        raise SystemExit(f"Cache fingerprint differs from build-gecko.sh: {option}")

for token in ('"diff", "--name-only"', "previous_paths", "946684800", "os.utime"):
    if token not in normalize:
        raise SystemExit(f"Gecko source mtime safety is missing: {token}")
if "gecko-obj-cache-state.json" not in normalize or "gecko_revision" not in record:
    raise SystemExit("Gecko cached source-state metadata is not checked/recorded")

restore = workflow.find("- name: Restore Gecko object directory")
prepare = workflow.find("- name: Prepare Gecko object-cache fingerprint")
normalize_step = workflow.find("- name: Normalize unchanged Gecko source timestamps")
build = workflow.find("- name: Build Gecko")
verify = workflow.find("- name: Verify Gecko object directory and source revision")
record_step = workflow.find("- name: Record Gecko source state represented by object directory")
measure = workflow.find("- name: Measure Gecko object directory for cache quota")
save = workflow.find("- name: Save Gecko object directory for future runners")
stats = workflow.find("- name: Report Gecko compiler cache statistics")
positions = (prepare, restore, normalize_step, build, verify, record_step, measure, save, stats)
if min(positions) < 0 or list(positions) != sorted(positions):
    raise SystemExit("Gecko object-cache prepare/restore/normalize/build/verify/save ordering is invalid")

restore_block = workflow[restore:normalize_step]
save_block = workflow[save:stats]
for token in ("upstream/engine/firefox/obj-*", "gecko-obj-cache-state.json"):
    if token not in restore_block or token not in save_block:
        raise SystemExit(f"Gecko object cache must restore and save both object data and metadata: {token}")
if "hashFiles('gecko-build-compatibility.txt')" not in restore_block:
    raise SystemExit("Gecko object cache key is not bound to the toolchain fingerprint")
if "hashFiles('gecko-source-state.txt')" not in restore_block:
    raise SystemExit("Gecko object cache key is not bound to the Gecko source state")
if "restore-keys:" not in restore_block or "gecko-obj-v2-" not in restore_block:
    raise SystemExit("Compatible incremental cache fallback is missing")
if "8000" not in workflow[measure:save]:
    raise SystemExit("Gecko object cache quota guard is missing")
if "--use-sccache --auto-clobber" not in workflow[build:verify]:
    raise SystemExit("Gecko build is not using sccache and the expected incremental build mode")

# Functional test: changed paths from either the prior cache build or this
# checkout retain fresh mtimes; unchanged tracked files can be normalized.
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp) / "upstream" / "engine" / "firefox"
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "cache-test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Cache Test"], check=True)
    (root / "unchanged.cpp").write_text("unchanged\n")
    (root / "previously_patched.cpp").write_text("baseline\n")
    (root / "currently_patched.cpp").write_text("baseline\n")
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
    revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()

    # Simulate a file modified in the prior cached build and now reverted.
    (root / "previously_patched.cpp").write_text("cached patched content\n")
    state_file = Path(temp) / "gecko-obj-cache-state.json"
    state_file.write_text(json.dumps({"gecko_revision": revision, "paths": ["previously_patched.cpp"]}))
    subprocess.run(["git", "-C", str(root), "checkout", "--", "previously_patched.cpp"], check=True)

    # Simulate a current patch and force fresh timestamps on all three files.
    (root / "currently_patched.cpp").write_text("current patch\n")
    now = time.time()
    for name in ("unchanged.cpp", "previously_patched.cpp", "currently_patched.cpp"):
        os.utime(root / name, (now, now))

    env = os.environ.copy()
    env["GITHUB_WORKSPACE"] = str(temp)
    subprocess.run(
        ["python3", str(workspace / "tools/normalize-gecko-source-mtimes.py"), str(root)],
        check=True, env=env,
    )
    baseline_time = 946684800
    if (root / "unchanged.cpp").stat().st_mtime != baseline_time:
        raise SystemExit("Unchanged Gecko source was not normalized")
    if (root / "previously_patched.cpp").stat().st_mtime <= baseline_time:
        raise SystemExit("Previously patched/reverted Gecko source was incorrectly normalized")
    if (root / "currently_patched.cpp").stat().st_mtime <= baseline_time:
        raise SystemExit("Currently patched Gecko source was incorrectly normalized")

    subprocess.run(
        ["python3", str(workspace / "tools/record-gecko-obj-cache-state.py"), str(root), str(state_file)],
        check=True,
    )
    recorded = json.loads(state_file.read_text())
    if recorded["gecko_revision"] != revision or recorded["paths"] != ["currently_patched.cpp"]:
        raise SystemExit("Gecko cache source-state metadata did not record current changed paths")

print("Gecko object-cache compatibility, workflow ordering, metadata persistence, and mtime safety validated.")
