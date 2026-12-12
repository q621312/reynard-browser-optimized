# iOS VideoToolbox IOSurface output audit

## Verified upstream behavior

Reynard 0.24.3 applies `patches/dom/media/platforms/apple/AppleVTDecoder.cpp.patch` after the pinned Gecko checkout. This upstream patch already selects IOSurface-backed output on physical UIKit devices when a compositor exists and is not the software WebRender compositor. The iOS Simulator and software-compositor configurations retain the planar-copy path.

The Gecko source already includes the UIKit-compatible VideoToolbox output configuration and the MacIOSurface/WebRender texture consumers. Therefore, forcing another preference or changing compositor policy would be redundant and potentially harmful.

## Overlay change

The private overlay adds only a decoder initialization log identifying the selected `planar-copy` or `IOSurface` image-output path. It does not alter decoder selection, output formats, compositor policy, or fallback behavior.

## Validation and limitations

The validator checks the constructor's UIKit-specific branch (not the earlier UIKit include guard), simulator software fallback, physical-device compositor selection, software-compositor fallback, planar-copy implementation, VideoToolbox IOSurface configuration, UIKit OpenGLES compatibility, and the relevant layers/WebRender build entries.

This is source validation, not a Gecko compile or device test. It does not prove a particular live stream uses AppleVTDecoder: JavaScript FLV/WebCodecs/Canvas paths may bypass it. No performance or thermal improvement is claimed from this diagnostic-only change.
