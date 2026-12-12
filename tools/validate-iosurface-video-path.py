#!/usr/bin/env python3
"""Validate Reynard's existing UIKit VideoToolbox IOSurface output path."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()

def read(relative):
    path = root / relative
    if not path.is_file():
        raise SystemExit(f"Missing required source: {relative}")
    return path.read_text()

decoder = read("dom/media/platforms/apple/AppleVTDecoder.cpp")
constructor_start = decoder.find("AppleVTDecoder::AppleVTDecoder(")
if constructor_start < 0:
    raise SystemExit("AppleVTDecoder constructor not found.")
constructor_end = decoder.find("AppleVTDecoder::~AppleVTDecoder(", constructor_start)
if constructor_end < 0:
    raise SystemExit("AppleVTDecoder constructor end not found.")
constructor = decoder[constructor_start:constructor_end]
uikit_start = constructor.find("#ifdef MOZ_WIDGET_UIKIT")
if uikit_start < 0:
    raise SystemExit("UIKit image-output selection block is missing.")
uikit_end = constructor.find("#else", uikit_start)
if uikit_end < 0:
    raise SystemExit("UIKit selection must retain the non-UIKit branch.")
uikit = constructor[uikit_start:uikit_end]
if "#  if TARGET_OS_SIMULATOR" not in uikit or "mUseSoftwareImages(true)" not in uikit:
    raise SystemExit("Simulator must retain the software-image path.")
if "mUseSoftwareImages(!aKnowsCompositor ||" not in uikit:
    raise SystemExit("Physical UIKit compositor-aware IOSurface selection was lost.")
if "WebRenderCompositor::SOFTWARE" not in uikit:
    raise SystemExit("Physical UIKit software-compositor fallback was lost.")
if 'LOG("AppleVTDecoder: {} image output path"' not in constructor:
    raise SystemExit("Decoder output-path diagnostic is missing.")
if "VideoData::CreateAndCopyData(" not in decoder:
    raise SystemExit("Software planar-copy fallback path was removed.")

output_start = decoder.find("CFDictionaryRef AppleVTDecoder::CreateOutputConfiguration()")
if output_start < 0:
    raise SystemExit("VideoToolbox output configuration method is missing.")
output = decoder[output_start:]
if "kCVPixelBufferIOSurfacePropertiesKey" not in output:
    raise SystemExit("IOSurface output configuration is missing.")
if "kCVPixelBufferOpenGLESCompatibilityKey" not in output:
    raise SystemExit("UIKit OpenGLES compatibility key from Reynard patch is missing.")
if "kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange" not in output or "kCVPixelFormatType_420YpCbCr8BiPlanarFullRange" not in output:
    raise SystemExit("Existing bi-planar VideoToolbox output formats are missing.")

layers = read("gfx/layers/moz.build")
for required in ("MacIOSurfaceImage.cpp", "NativeLayerCA.mm", "opengl/MacIOSurfaceTextureClientOGL.cpp", "opengl/MacIOSurfaceTextureHostOGL.cpp"):
    if required not in layers:
        raise SystemExit(f"UIKit IOSurface layer component is missing from gfx/layers build graph: {required}")
if 'if CONFIG["MOZ_WIDGET_TOOLKIT"] in ("cocoa", "uikit"):' not in layers:
    raise SystemExit("MacIOSurface/NativeLayerCA platform build guard changed.")

webrender = read("gfx/webrender_bindings/moz.build")
if 'if CONFIG["MOZ_WIDGET_TOOLKIT"] in ("cocoa", "uikit"):' not in webrender or "RenderMacIOSurfaceTextureHost.cpp" not in webrender:
    raise SystemExit("WebRender IOSurface texture host is not guarded into the UIKit build.")

print("UIKit simulator/software fallback, physical compositor-selected IOSurface path, planar-copy fallback, and UIKit IOSurface build entries are present.")
