#!/bin/bash
set -euo pipefail

OVERLAY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"
PATCH_SOURCE="$OVERLAY_ROOT/overrides/patches"
PATCH_DEST="$SOURCE_ROOT/patches"

if [[ ! -d "$SOURCE_ROOT/engine/firefox" || ! -d "$PATCH_SOURCE" ]]; then
  echo "Expected an initialized upstream checkout and overlay patches." >&2
  exit 1
fi

mkdir -p "$PATCH_DEST"
cp -R "$PATCH_SOURCE/." "$PATCH_DEST/"

# Reynard 0.24.3 carries an IOSurfacePort migration for
# SurfaceDescriptorMacIOSurface. It changes the IPC schema and every producer
# and consumer as one unit. This overlay deliberately defers that migration,
# so exclude the complete descriptor-migration patch group rather than leaving
# a partially migrated WebGPU/GL producer or texture-host consumer behind.
deferred_iosurface_descriptor_patches=(
  "dom/webgpu/SharedTextureMacIOSurface.cpp.patch"
  "gfx/gl/SharedSurfaceIO.cpp.patch"
  "gfx/layers/ipc/LayersSurfaces.ipdlh.patch"
  "gfx/layers/opengl/MacIOSurfaceTextureClientOGL.cpp.patch"
  "gfx/layers/opengl/MacIOSurfaceTextureHostOGL.cpp.patch"
)

for relative_patch in "${deferred_iosurface_descriptor_patches[@]}"; do
  patch_path="$PATCH_DEST/$relative_patch"
  if [[ -f "$patch_path" ]]; then
    rm "$patch_path"
    echo "Deferred incomplete IOSurface descriptor migration: $relative_patch"
  fi
done

for relative_patch in "${deferred_iosurface_descriptor_patches[@]}"; do
  if [[ -e "$PATCH_DEST/$relative_patch" ]]; then
    echo "Failed to exclude deferred IOSurface descriptor patch: $relative_patch" >&2
    exit 1
  fi
done

# Parse the callback ownership patch before apply-patches.sh runs. This catches
# malformed unified-diff metadata (including a missing final newline) at staging
# time instead of leaving the upstream interactive patch script to fail later.
callback_patch="$PATCH_DEST/dom/media/platforms/apple/zzzz-frame-ref-error-cleanup.patch"
if [[ ! -f "$callback_patch" || ! "$callback_patch" =~ \.patch$ ]]; then
  echo "Missing callback ownership patch: $callback_patch" >&2
  exit 1
fi
if [[ "$(tail -c 1 "$callback_patch" | wc -l | tr -d ' ')" != "1" ]]; then
  echo "Callback ownership patch must end with a newline: $callback_patch" >&2
  exit 1
fi
git apply --stat "$callback_patch" >/dev/null

echo "Installed private Gecko patch overrides into $PATCH_DEST"
