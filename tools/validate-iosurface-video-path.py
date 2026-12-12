#!/usr/bin/env python3
"""Validate the opt-in UIKit VideoToolbox IOSurface output experiment."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()

def read(relative):
    path = root / relative
    if not path.is_file():
        raise SystemExit(f"Missing required source: {relative}")
    return path.read_text()

decoder = read("dom/media/platforms/apple/AppleVTDecoder.cpp")
if decoder.count('mUseSoftwareImages(!Preferences::GetBool(\n          "media.apple.video-decoder.use-iosurface-output", false))') != 1:
    raise SystemExit("UIKit IOSurface output must remain opt-in and default OFF.")
if '#include "mozilla/Preferences.h"' not in decoder:
    raise SystemExit("AppleVTDecoder preference access include is missing.")
if "mUseSoftwareImages(true)" in decoder:
    raise SystemExit("Unconditional UIKit software-image output remains.")
if 'LOG("AppleVTDecoder: {} image output path"' not in decoder:
    raise SystemExit("Decoder initialization must report the selected image output path.")
if "VideoData::CreateAndCopyData(" not in decoder:
    raise SystemExit("The original planar-copy fallback path was removed.")
if "CVPixelBufferGetIOSurface(aImage)" not in decoder:
    raise SystemExit("IOSurface output extraction is missing.")
if "VideoToolbox frame has no IOSurface" not in decoder:
    raise SystemExit("Missing IOSurface must be rejected safely.")
if decoder.index("if (!surface)") < decoder.index("WrapUnderGetRule("):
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

print("UIKit IOSurface output is opt-in/default-OFF; planar fallback, null-surface guard, IOSurface texture path, and UIKit build entries are present.")
