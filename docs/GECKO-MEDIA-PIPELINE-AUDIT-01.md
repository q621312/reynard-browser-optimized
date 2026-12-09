# Gecko Media Pipeline Audit — iOS 15/16 — 01

Date: 2026-12-09

## Exact source baseline

- Firefox tag: `FIREFOX_161_0_1_RELEASE`
- Resolved immutable Gecko commit: `33d569888c777e03a147c8318550602589eca55d`
- Upstream source files inspected:
  - `dom/media/platforms/apple/AppleVTDecoder.cpp`
  - `dom/media/platforms/apple/AppleVTDecoder.h`
  - `dom/media/platforms/apple/AppleDecoderModule.cpp`
- Reynard baseline: `minh-ton/reynard-browser` tag `0.24.3`.
- The upstream `AppleVTDecoder.cpp` blob at the pinned tag has SHA `b4b2b871df42953e9b2632e7a0c533ccd09cabf2`, matching the base blob referenced by the Reynard patch. This confirms that the patch is being reviewed against the intended source revision.

## Findings

### A. The native Apple VideoToolbox path has a clear zero-copy vs copy-out branch

In `AppleVTDecoder::OutputFrame()`:

- When `mUseSoftwareImages == true`, Gecko locks the CVPixelBuffer, reads the three planar YUV planes and calls `VideoData::CreateAndCopyData()`. This copies decoded image data into Gecko-owned image storage.
- When `mUseSoftwareImages == false`, Gecko attaches color metadata, obtains the IOSurface from the CVPixelBuffer, wraps it in `MacIOSurface` / `MacIOSurfaceImage`, and calls `VideoData::CreateFromImage()`. This avoids the explicit CPU plane-copy path and gives the compositor an IOSurface-backed image.

The Reynard 0.24.3 source patch changes the UIKit constructor policy from always using software images to:
- simulator: keep software images;
- physical device: use software images only when no compositor is available or the compositor type is SOFTWARE.

Its output configuration also selects the iOS OpenGLES compatibility key and, for the IOSurface path, requests an IOSurface-backed bi-planar YUV output. This is a meaningful optimization candidate, but it is only beneficial when the actual device compositor can consume the IOSurface path correctly. It must be measured for frame pacing, GPU cost, CPU copies, memory retention and visual correctness.

### B. The IOSurface output can reach WebRender through an EAGL texture path

The pinned Gecko source contains a concrete IOSurface-to-WebRender path:
- `MacIOSurfaceImage::GetTextureClient()` creates a `MacIOSurfaceTextureData` wrapper around the existing surface.
- `MacIOSurfaceTextureHostOGL` resolves the IOSurface by ID and registers it as an external WebRender image.
- `RenderMacIOSurfaceTextureHost` uses `GLContextEAGL` on iOS and binds the IOSurface planes as GL textures through `MacIOSurface::BindTexImage()`.

This confirms that the `mUseSoftwareImages == false` branch is not merely a different CPU image container: it can hand the VideoToolbox IOSurface into the iOS WebRender/EAGL texture pipeline without the explicit YUV plane copy in `OutputFrame()`. It is a strong optimization candidate. It is not proof that the entire pipeline is zero-copy: compositor sampling, synchronization, color conversion, GPU bandwidth and surface lifetime still have costs.

### C. The iOS 17 availability guard causes an observability and capability-probe problem on iOS 15/16

The Reynard patch wraps the following query in `if (__builtin_available(iOS 17.0, *))`. This guard is consistent with the iOS 17 availability introduced for the property in newer Apple SDK headers; it must not be removed blindly just because older macOS SDK headers exposed a similarly named key.

```cpp
VTSessionCopyProperty(
    mSession,
    kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
    kCFAllocatorDefault, &isUsingHW);
```

The upstream class initializes `mIsHardwareAccelerated(false)` and exposes that value through `IsHardwareAccelerated()`. On iOS 15/16, the guarded query is skipped, so the value remains false even if VideoToolbox actually selected a hardware decoder.

Consequences:
- On iOS 15/16, `mIsHardwareAccelerated` remains false because the session property is not queried. This value must be treated as **unknown**, not as proof that the active session is software-decoded.
- Per-frame performance flags that use `mIsHardwareAccelerated` can mislabel an unknown hardware state as software playback.
- `AppleDecoderModule::CanCreateHWDecoder()` creates a decoder and calls `IsHardwareAccelerated()` to verify codecs other than H.264. This can conservatively reject or fail to positively identify hardware capability on iOS 15/16. The actual decoder session may still use VideoToolbox's platform-default hardware selection; the source inspection alone cannot establish which decoder was selected.
- H.264 has a separate `VTIsHardwareDecodeSupported()` capability path and returns true without relying on this probe, so its capability classification is not affected in the same way; however, instance-level hardware/software telemetry remains unknown on these OS versions.

Do not "fix" this by unconditionally calling an API whose availability is restricted. Use a conservative tri-state model (hardware confirmed / software confirmed / unknown), and prevent unknown from being reported as confirmed software. For decoder capability verification, distinguish platform codec capability from confirmed session-level hardware use. Keep normal VideoToolbox fallback.

### D. The force-hardware preference is an iOS 17+ strict request, not a universal hardware switch

The overlay adds `media.apple.hardware-video-decoding.force` and attempts to use `kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder`. Newer Apple SDK headers mark this strict-require key as iOS 17+. `CreateDecoderSpecification(bool)` correctly returns null before constructing that dictionary on earlier iOS versions.

On iOS 15/16:
- The strict requirement cannot be sent.
- A null specification leaves VideoToolbox's default decoder selection in control; it does not prove hardware decoding is disabled.
- The preference therefore cannot guarantee hardware decoding on these OS versions.

Any UI should communicate the actual availability of this strict option, and normal hardware selection should remain enabled according to Gecko's existing capability and blacklist logic.

### E. Native Gecko video decode is not the same as a JavaScript/Canvas live-stream player

The inspected `AppleVTDecoder` path handles Gecko's native platform decoder pipeline for supported media streams (H.264, HEVC, VP9, AV1 subject to platform and build support).

A site player that demuxes FLV in JavaScript/WASM and paints frames into Canvas/WebGL may bypass this decoder entirely. In that case:
- Changing `AppleVTDecoder` will not accelerate the actual decode stage.
- Canvas upload, WebGL texture updates, color conversion, JS/WASM demux/decode, timers and frame callbacks may dominate CPU/GPU use.
- The browser must first identify which pipeline is active before attributing heat to Gecko's native decoder.

For the user's previously inspected live page, a canvas-based player was observed. That makes the JS/WASM/Canvas route a high-priority investigation, but it is not sufficient evidence by itself to identify the exact decoder implementation.

### F. Native decoder currently uses asynchronous VideoToolbox decompression

The source uses `kVTDecodeFrame_EnableAsynchronousDecompression` and queues output frames in a reorder queue. The frame path includes:
1. compressed `MediaRawData` sample;
2. `CMBlockBuffer` / `CMSampleBuffer`;
3. asynchronous `VTDecompressionSessionDecodeFrame`;
4. CVPixelBuffer output;
5. software copy-out or IOSurface wrapping;
6. Gecko video frame queue and compositor.

The source itself includes a FIXME around the input sample buffer ownership/copying. This is a potential optimization investigation, not an automatic safe change: the sample bytes must remain alive until VideoToolbox finishes using them. Any buffer reuse must preserve lifetime and asynchronous callback correctness.

## Priority actions

1. **Fix hardware state reporting first**
   - Introduce an explicit unknown state for iOS 15/16 where the hardware property cannot be queried.
   - Ensure telemetry and performance flags do not falsely call unknown hardware state "software".
   - Review HEVC hardware capability probing so the iOS 15/16 path does not produce a false negative.
   - Do not claim success until compile and device validation.

2. **Validate IOSurface path on physical hardware**
   - Confirm the actual compositor type on each target OS/device.
   - Confirm the IOSurface external-image path reaches the EAGL/WebRender compositor without a CPU readback or intermediate copy.
   - Verify CVPixelBuffer IOSurface backing and output pixel format.
   - Compare CPU time, GPU time, dropped frames, memory footprint and sustained thermal behavior against software copy-out.
   - Keep software-image fallback when IOSurface/compositor interop is unavailable.

3. **Classify the real live-stream path**
   - Determine whether the stream uses native HTMLMediaElement/MSE decode, WebCodecs, or a JavaScript/WASM + Canvas/WebGL player.
   - Collect player codec, frame dimensions, frame cadence, decode callback timing and dropped-frame data where available.
   - Avoid injecting per-frame logging into production builds; use opt-in diagnostics and sampled counters.

4. **Investigate the input sample lifetime FIXME**
   - Trace MediaRawData ownership across asynchronous VideoToolbox callbacks.
   - Only attempt zero-copy input reuse after proving buffer lifetime, alignment and callback completion semantics.
   - Benchmark before and after; do not risk use-after-free for a theoretical copy reduction.

## Current conclusion

The first concrete native-video optimization target is not an unconditional "force hardware" toggle. It is:
- correct iOS 15/16 hardware-state detection and HEVC capability probing;
- verified IOSurface-backed output with no unnecessary CPU plane copies;
- accurate classification of the user's Canvas-based live-stream path.

No engine source code has been changed in this audit. These findings are source-backed and should guide the first implementation patch.
