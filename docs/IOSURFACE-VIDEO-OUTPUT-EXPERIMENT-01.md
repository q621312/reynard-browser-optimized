# iOS VideoToolbox IOSurface output audit

## Corrected finding

The pinned Gecko source by itself initializes `mUseSoftwareImages(true)` for UIKit. However, Reynard 0.24.3 applies `patches/dom/media/platforms/apple/AppleVTDecoder.cpp.patch` before private overlay patches. That upstream patch changes the physical-device UIKit policy: IOSurface-backed images are already selected when a compositor is present and is not the software WebRender compositor. The iOS Simulator retains the software-image path.

The earlier opt-in preference proposal was therefore incorrect: adding a preference with a default of false would have overridden the established compositor-aware policy and could have forced extra frame copies on devices that already support IOSurface output.

## Corrected change

- Preserve Reynard's existing compositor-aware image selection exactly.
- Add a decoder initialization log showing whether the planar-copy or IOSurface path was selected.
- Replace the IOSurface assertion with a checked failure path that rejects the decode promise if VideoToolbox unexpectedly returns a non-IOSurface buffer.
- Keep the original planar-copy path untouched for software compositor and simulator configurations.

## Validation and limitations

The source validator runs after the complete upstream Gecko patch queue and checks the effective UIKit selection policy, software fallback, IOSurface extraction and consumer path, null-surface handling, and UIKit layer/WebRender build entries.

This source validation is not a Gecko compile or device test. It does not prove that a particular live stream uses AppleVTDecoder: JavaScript FLV/WebCodecs/Canvas paths may bypass it. Verify codec, compositor type, frame pacing, color, memory, CPU, and temperature on physical iOS devices before claiming performance improvement.
