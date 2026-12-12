#!/usr/bin/env bash
set -euo pipefail

UPSTREAM_DIR="${1:?usage: prepare-gecko-obj-cache.sh <upstream-dir>}"
FIREFOX_DIR="$UPSTREAM_DIR/engine/firefox"
FINGERPRINT_FILE="${GITHUB_WORKSPACE:-$PWD}/gecko-build-fingerprint.txt"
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

{
  echo "schema=gecko-obj-cache-v1"
  echo "target=$TARGET"
  echo "gecko_revision=$(git -C "$FIREFOX_DIR" rev-parse HEAD)"
  echo "gecko_source_diff_sha256=$(git -C "$FIREFOX_DIR" diff --binary HEAD | shasum -a 256 | awk '{print $1}')"
  echo "build_gecko_script_sha256=$(shasum -a 256 "$UPSTREAM_DIR/tools/development/build-gecko.sh" | awk '{print $1}')"
  echo "mozconfig_sha256=$(shasum -a 256 "$TMP_MOZCONFIG" | awk '{print $1}')"
  echo "mozconfig_begin"
  cat "$TMP_MOZCONFIG"
  echo "mozconfig_end"
  echo "runner_os=$(sw_vers -productVersion)"
  echo "runner_arch=$(uname -m)"
  echo "workspace=${GITHUB_WORKSPACE:-$PWD}"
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
  echo "cxx=${CXX:-clang++}"
  echo "ld=${LD:-ld64.lld}"
  echo "moz_nospam=${MOZ_NOSPAM:-}"
  echo "developer_dir=${DEVELOPER_DIR:-}"
  echo "sdkroot=${SDKROOT:-}"
} > "$FINGERPRINT_FILE"

echo "Gecko object cache fingerprint:"
cat "$FINGERPRINT_FILE"
echo "Object directory pattern: $FIREFOX_DIR/obj-*"
