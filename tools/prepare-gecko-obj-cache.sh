#!/usr/bin/env bash
set -euo pipefail

UPSTREAM_DIR="${1:?usage: prepare-gecko-obj-cache.sh <upstream-dir>}"
FIREFOX_DIR="$UPSTREAM_DIR/engine/firefox"
WORKSPACE="${GITHUB_WORKSPACE:-$PWD}"
COMPATIBILITY_FILE="$WORKSPACE/gecko-build-compatibility.txt"
SOURCE_STATE_FILE="$WORKSPACE/gecko-source-state.txt"
TARGET="aarch64-apple-ios"

[[ -d "$FIREFOX_DIR/.git" || -f "$FIREFOX_DIR/.git" ]] || {
  echo "Gecko checkout not found: $FIREFOX_DIR" >&2
  exit 1
}
command -v sccache >/dev/null 2>&1 || {
  echo "sccache is required before preparing the Gecko object cache" >&2
  exit 1
}

SCCACHE_BIN="${SCCACHE_PATH:-$(command -v sccache)}"
TMP_MOZCONFIG="$(mktemp)"
trap 'rm -f "$TMP_MOZCONFIG"' EXIT

cat > "$TMP_MOZCONFIG" <<EOF
ac_add_options --enable-application=mobile/ios
ac_add_options --target=$TARGET
ac_add_options --enable-ios-target=13.0
ac_add_options --enable-optimize
ac_add_options --enable-release
ac_add_options --enable-rust-simd
ac_add_options --enable-lto
ac_add_options --disable-debug
ac_add_options --disable-tests
ac_add_options --enable-bootstrap
mk_add_options 'export RUSTC_WRAPPER=$SCCACHE_BIN'
ac_add_options --with-ccache=$SCCACHE_BIN
mk_add_options AUTOCLOBBER=1
EOF

SOURCE_DIFF_SHA="$(git -C "$FIREFOX_DIR" diff --binary HEAD | shasum -a 256 | awk '{print $1}')"
UNTRACKED_SHA="$(python3 - "$FIREFOX_DIR" <<'PY'
import hashlib
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
paths = subprocess.check_output(
    ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"]
).split(b"\0")
digest = hashlib.sha256()
for raw in sorted(p for p in paths if p):
    path = root / raw.decode("utf-8", "surrogateescape")
    if path.is_file() and not path.is_symlink():
        digest.update(raw)
        digest.update(hashlib.sha256(path.read_bytes()).digest())
print(digest.hexdigest())
PY
)"

{
  echo "schema=gecko-obj-compat-v2"
  echo "target=$TARGET"
  echo "gecko_revision=$(git -C "$FIREFOX_DIR" rev-parse HEAD)"
  echo "build_gecko_script_sha256=$(shasum -a 256 "$UPSTREAM_DIR/tools/development/build-gecko.sh" | awk '{print $1}')"
  echo "mozconfig_sha256=$(shasum -a 256 "$TMP_MOZCONFIG" | awk '{print $1}')"
  echo "mozconfig_begin"
  cat "$TMP_MOZCONFIG"
  echo "mozconfig_end"
  echo "runner_os=$(sw_vers -productVersion)"
  echo "runner_arch=$(uname -m)"
  echo "workspace=$WORKSPACE"
  echo "xcode_select=$(xcode-select -p)"
  echo "xcode=$(xcodebuild -version | tr '\n' ';')"
  echo "iphoneos_sdk=$(xcrun --sdk iphoneos --show-sdk-version)"
  echo "iphoneos_sdk_path=$(xcrun --sdk iphoneos --show-sdk-path)"
  echo "clang_path=$(command -v clang)"
  echo "clang=$(clang --version | head -n 1)"
  echo "ld64_lld_path=$(command -v ld64.lld)"
  echo "ld64_lld=$(ld64.lld --version 2>&1 | head -n 1)"
  echo "sccache_path=$SCCACHE_BIN"
  echo "sccache_version=$(sccache --version)"
  echo "rust_toolchain=$(rustup show active-toolchain)"
  echo "rustc=$(rustc -Vv | tr '\n' ';')"
  echo "rust_targets=$(rustup target list --installed | tr '\n' ';')"
  echo "cargo=$(cargo -V)"
  echo "python=$(python3 --version 2>&1)"
  echo "cc=${CC:-clang}"
  echo "cc_path=$(command -v "${CC:-clang}")"
  echo "cxx=${CXX:-clang++}"
  echo "cxx_path=$(command -v "${CXX:-clang++}")"
  echo "ld=${LD:-ld64.lld}"
  echo "ld_path=$(command -v "${LD:-ld64.lld}")"
  echo "cflags=${CFLAGS:-}"
  echo "cxxflags=${CXXFLAGS:-}"
  echo "ldflags=${LDFLAGS:-}"
  echo "mozconfig_env=${MOZCONFIG:-}"
  echo "mozbuild_state_path=${MOZBUILD_STATE_PATH:-}"
  echo "moz_objdir=${MOZ_OBJDIR:-}"
  echo "moz_make_flags=${MOZ_MAKE_FLAGS:-}"
  echo "makeflags=${MAKEFLAGS:-}"
  echo "moz_nospam=${MOZ_NOSPAM:-}"
  echo "developer_dir=${DEVELOPER_DIR:-}"
  echo "sdkroot=${SDKROOT:-}"
} > "$COMPATIBILITY_FILE"

{
  echo "gecko_source_diff_sha256=$SOURCE_DIFF_SHA"
  echo "gecko_untracked_source_sha256=$UNTRACKED_SHA"
} > "$SOURCE_STATE_FILE"

echo "Gecko object-cache compatibility fingerprint:"
cat "$COMPATIBILITY_FILE"
echo "Gecko source-state fingerprint:"
cat "$SOURCE_STATE_FILE"
echo "Object directory pattern: $FIREFOX_DIR/obj-*"
