# iOS VideoToolbox IOSurface output experiment

## Finding

At Gecko revision `33d569888c777e03a147c8318550602589eca55d`, the UIKit constructor hard-codes `AppleVTDecoder::mUseSoftwareImages = true`. Its output path locks the VideoToolbox pixel buffer and calls `VideoData::CreateAndCopyData()` for every decoded frame. That copies decoded YUV data into Gecko's image allocation even when VideoToolbox itself is hardware accelerated.

The same pinned source already compiles the IOSurface image, texture-client, WebRender texture-host, and NativeLayerCA implementations for `MOZ_WIDGET_TOOLKIT == "uikit"`. The existing non-software output path requests a bi-planar IOSurface-backed pixel buffer and wraps the returned surface in `MacIOSurfaceImage`.

## Change

- Add an iOS-only opt-in preference: `media.apple.video-decoder.use-iosurface-output`.
- Default remains `false`; the current planar-copy behavior is unchanged unless explicitly enabled.
- When enabled, VideoToolbox output is passed through the existing IOSurface/WebRender path instead of copying each frame through `CreateAndCopyData()`.
- Add a decoder-initialization log identifying `planar-copy` versus `IOSurface` output.
- If VideoToolbox fails to return an IOSurface while the experimental path is selected, reject that decoder frame cleanly instead of dereferencing a null surface.

## Safety and scope

This is an opt-in experiment, not the new default. The UIKit IOSurface path compiles in the pinned source graph, but source inspection alone does not prove that every device/codec/stream works correctly. Keep the preference off until a full arm64 iOS build and device testing pass. Test H.264/HEVC, SDR/HDR, foreground/background transitions, tab switching, and live video. Verify frame pacing, color correctness, memory, CPU, and temperature on iPhone 12 mini / iOS 16.2; also check iOS 15 compatibility.

The preference affects only Gecko's Apple VideoToolbox decoder. It does not redirect custom JavaScript/WASM FLV decoders or guarantee that a Canvas/WebCodecs player uses this path. No thermal or performance improvement is claimed before measurements.
