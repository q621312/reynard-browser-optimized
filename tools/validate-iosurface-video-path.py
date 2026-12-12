#!/usr/bin/env python3
"""Validate the existing UIKit VideoToolbox IOSurface output path."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()

def read(relative):
    path = root / relative
    if not path.is_file():
        raise SystemExit(f"Missing required source: {relative}")
    return path.read_text()

decoder = read("dom/media/platforms/apple/AppleVTDecoder.cpp")
# The upstream Reynard Gecko patch already enables IOSurface images on
# physical UIKit devices when a non-software WebRender compositor is present.
# Preserve that selection policy; do not add a second preference that can
# accidentally force software copies on every iOS device.
uikit = decoder.split("#ifdef MOZ_WIDGET_UIKIT", 1)[1].split("#else", 1)[0]
if "mUseSoftwareImages(!aKnowsCompositor ||" not in uikit:
    raise SystemExit("UIKit compositor-aware IOSurface selection was lost.")
if "WebRenderCompositor::SOFTWARE" not in uikit:
    raise SystemExit("UIKit software-compositor fallback was lost.")
if 'LOG("AppleVTDecoder: {} image output path"' not in decoder:
    raise SystemExit("Decoder initialization must report the selected image output path.")
if "VideoData::CreateAndCopyData(" not in decoder:
    raise SystemExit("The software planar-copy fallback path was removed.")
if "CVPixelBufferGetIOSurface(aImage)" not in decoder:
    raise SystemExit("IOSurface output extraction is missing.")
if "VideoToolbox frame has no IOSurface" not in decoder:
    raise SystemExit("Missing IOSurface must be rejected safely.")
surface_read = decoder.index("CVPixelBufferGetIOSurface(aImage)")
null_check = decoder.index("if (!surface)", surface_read)
surface_use = decoder.index("new MacIOSurface(std::move(surface)", null_check)
if not surface_read < null_check < surface_use:
    raise SystemExit("IOSurface null check must follow acquisition and precede surface use.")

output = decoder.split("CFDictionaryRef AppleVTDecoder::CreateOutputConfiguration()", 1)[1]
if "kCVPixelBufferIOSurfacePropertiesKey" not in output:
    raise SystemExit("IOSurface output configuration is missing.")
if "kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange" not in output or "kCVPixelFormatType_420YpCbCr8BiPlanarFullRange" not in output:
    raise SystemExit("Existing bi-planar VideoToolbox output formats are missing.")

layers = read("gfx/layers/moz.build")
if 'if CONFIG["MOZ_WIDGET_TOOLKIT"] in ("cocoa", "uikit"):' not in layers:
    raise SystemExit("MacIOSurface/NativeLayerCA platform build guard changed.")
for required in ("MacIOSurfaceImage.cpp", "NativeLayerCA.mm", "opengl/MacIOSurfaceTextureClientOGL.cpp", "opengl/MacIOSurfaceTextureHostOGL.cpp"):
    if required not in layers:
        raise SystemExit(f"UIKit IOSurface layer component is not in the expected build graph: {required}")

webrender = read("gfx/webrender_bindings/moz.build")
if 'if CONFIG["MOZ_WIDGET_TOOLKIT"] in ("cocoa", "uikit"):' not in webrender or "RenderMacIOSurfaceTextureHost.cpp" not in webrender:
    raise SystemExit("WebRender IOSurface texture host is not guarded into the UIKit build.")

print("UIKit compositor-selected IOSurface output, software-compositor fallback, planar-copy path, null-surface guard, and IOSurface build entries are present.")
