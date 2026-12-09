# Gecko Deep Optimization Audit — Phase 1

Date: 2026-12-09

## Scope and baseline

- Browser base: `minh-ton/reynard-browser` tag `0.24.3`.
- Reynard source commit: `7c091b9a7388bf3b7ae4a4809ce53cc02fb6d3d6`.
- Gecko release selector in the pinned app source: `FIREFOX_161_0_1_RELEASE` (`engine/release.txt`).
- Target: TrollStore on iOS 15 and iOS 16, including iPhone 7 / iPhone 12 mini class devices.
- This repository is an overlay, not a complete Gecko source checkout. The actual Firefox source is fetched as a submodule during CI. Deep engine changes must therefore be developed against the exact pinned Gecko release and checked against its build configuration.

## Initial verified findings

### 1. The current overlay is mostly app/lifecycle work, not a deep Gecko optimization set

Existing Gecko-side changes currently include:
- `widget/uikit/nsAppShell.mm`: lifecycle, thermal/power notifications, memory-pressure forwarding, wake-lock handling and GPU memory-pressure notification.
- `ipc/glue/NSExtensionProcessPriority.mm`: asynchronous RunningBoard process-priority registration.
- `dom/media/platforms/apple/AppleVTDecoder.*`: a hardware-decoder preference and fallback.
- `media/libcubeb/src/cubeb_audiounit_ios.mm`: `AVAudioSessionCategoryOptionMixWithOthers`.

The favicon and background session-flush reductions are app-layer changes. They should not be described as Gecko engine optimizations.

### 2. Critical compatibility finding: current forced-hardware preference does not reach iOS 15/16

The current `AppleVTDecoder::CreateDecoderSpecification(bool)` patch retains this early guard:

```cpp
if (!__builtin_available(iOS 17.0, *)) {
  return nullptr;
}
```

The new strict-hardware specification is constructed only after that guard. Therefore the added `media.apple.hardware-video-decoding.force` setting cannot create the strict hardware specification on iOS 15/16. The setting may appear in the UI, but it is not proof that the older target OS is being forced onto a hardware path.

Action: inspect the exact VideoToolbox API availability and the pre-existing Gecko selection logic for iOS 15/16. Implement only an API-compatible path, retain normal fallback, and verify the actual `UsingHardwareAcceleratedVideoDecoder` session property on device. Do not claim this setting fixes software-decoded Canvas/WASM/third-party FLV playback.

### 3. Process-priority override is a targeted scheduling change, not a general power optimization

The overlay changes `dispatch_sync(ProcessPriorityQueue(), ...)` to `dispatch_async(...)` for registration. This removes a caller-side wait while preserving serialized ordering on the same queue. It may delay acquisition of the RunningBoard assertion until the queue processes the request. Keep the upstream iOS 15–18 GPU/background priority correction intact. Validate registration/unregistration ordering, GPU availability after backgrounding, and child-process JIT/media behavior.

### 4. The UIKit app-shell override has a broad responsibility surface

The `nsAppShell.mm` patch adds lifecycle observation, thermal/power state notifications, memory-pressure forwarding, GPU memory-pressure handling and wake-lock integration. It is not a simple throttle. Before adding further policy, audit:
- observer registration/removal and duplicate lifecycle notifications;
- main-thread requirements and dispatch hops;
- memory-pressure level transitions and GPU flush frequency;
- wake-lock state consistency with app-level screen-awake preference;
- behavior across iOS 15 and iOS 16 scene/application lifecycle differences.

Do not add repeating timers or per-frame diagnostics.

### 5. Audio mixing change is narrow and needs device validation

The libcubeb patch adds `MixWithOthers` to the playback category options. It should be tested with background music, web audio, microphone capture, calls and route changes. Audio-session category/options can be changed by later activation paths, so inspect all category activation/deactivation call sites before treating the behavior as complete.

## Deep optimization work plan

Priority order:

1. **Establish exact Gecko source identity and build configuration**
   - Resolve the immutable commit behind `FIREFOX_161_0_1_RELEASE`.
   - Record iOS deployment target, compiler flags, enabled Gecko features and architecture.
   - Confirm all existing patches apply cleanly to this exact source.

2. **Media pipeline (highest user-visible priority)**
   - Trace the Apple VideoToolbox decoder path from demuxer/decoder selection through CVPixelBuffer output and compositor upload.
   - Separate native Gecko decode from WebCodecs, JavaScript, WASM, Canvas and third-party SDK paths.
   - Check pixel format, IOSurface use, copy/conversion count, frame queueing and dropped-frame behavior.
   - Fix the iOS 15/16 hardware-selection gap only where the OS API supports it.

3. **Rendering and compositor**
   - Profile WebRender invalidation, transaction generation, texture upload, overdraw and GPU process wakeups.
   - Avoid broad frame-rate caps; preserve foreground video cadence and input responsiveness.
   - Reduce redundant work only when call paths and traces prove it is redundant.

4. **SpiderMonkey and background page work**
   - Inspect timer throttling, event-loop wakeups, JIT policy, GC/CC scheduling and background-tab behavior.
   - Preserve JIT by default. Any JIT policy change must be benchmarked on A9/A10 and A14 class devices.
   - Do not suspend scripts or media indiscriminately where background audio, PiP or page correctness would break.

5. **Memory and caches**
   - Measure content/GPU process RSS and memory growth across tab counts.
   - Inspect image/font/decoded-surface caches and memory-pressure response.
   - Tune cache budgets by device memory class rather than applying one aggressive global cap.

6. **Networking**
   - Profile connection reuse, DNS/cache behavior, background retries and polling attributable to Gecko.
   - Avoid speculative changes to HTTP/2, HTTP/3 or socket pools without repeatable traces.

## Required validation gates

Every candidate engine patch must include:
- exact source path and upstream symbol;
- measured or reproducible problem statement;
- expected CPU/GPU/RSS/energy effect;
- iOS 15 and iOS 16 compile/apply validation;
- functional regression tests for JIT, tabs, audio, video, PiP, downloads and background/foreground transitions;
- rollback criteria.

A successful CI build proves compilation only. Thermal and energy improvements require repeatable on-device A/B tests under matched brightness, network, stream, resolution, frame rate and ambient conditions.

## Current status

This is an initial source-overlay audit, not a completed Gecko source profile. No speculative Gecko scheduling or rendering changes have been committed in this phase. The next task is to resolve and inspect the exact Firefox source revision and then build a focused media-pipeline audit before changing engine behavior.
