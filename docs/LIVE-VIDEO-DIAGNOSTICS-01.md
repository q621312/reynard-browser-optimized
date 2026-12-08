# Live video decoder diagnostics 01

Base: Reynard 0.24.3 / Gecko FIREFOX_161_0_1_RELEASE.

## Scope

This diagnostic-only patch adds one VIDEO-DIAG decoder initialization record and one first-output record per Apple VideoToolbox decoder instance.

The records include:
- Gecko codec enum (H264, HEVC, VP9, AV1);
- VideoToolbox's queried hardware-accelerated-decoder property, or unknown if the property query fails;
- whether Gecko selected its iOS software-image output path;
- coded dimensions and first decoded CVPixelBuffer dimensions;
- CoreVideo pixel format, plane count, and whether the output buffer is IOSurface-backed.

## Important interpretation

softwareImages=true describes Gecko's iOS output/conversion path. It does not mean that VideoToolbox decoded the compressed video in software. The hardware decoder result is reported independently from VTSessionCopyProperty.

This patch does not force hardware decoding, change the output pixel format, disable software-image conversion, throttle playback, alter frame scheduling, or change network/media behavior. Existing frame-drop warnings remain unchanged.

## Validation status

Source patch only until the Gecko build succeeds. It requires:
1. applying the patch against the pinned Gecko source;
2. building the TrollStore TIPA;
3. collecting the VIDEO-DIAG records from a real playback session;
4. testing the same live stream on iPhone 7 / iOS 15 and iPhone 12 mini / iOS 16.2.

No thermal improvement is claimed. The purpose is to distinguish decoder selection from the iOS image-output path before attempting a performance change.
