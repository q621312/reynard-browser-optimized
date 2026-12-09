# Gecko Image / Shared-Surface Memory Lifecycle Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `image/SurfaceCache.cpp`
  - `image/SurfaceCache.h`
  - `image/imgLoader.cpp`
  - `image/imgLoader.h`
  - `image/ImageCacheKey.h`
  - `gfx/layers/SourceSurfaceSharedData.h`
  - `gfx/layers/SourceSurfaceSharedData.cpp`
  - `gfx/thebes/gfxPlatform.cpp` (initial platform/memory subsystem review)

## 1. Image SurfaceCache already uses cost-based eviction and reuse

The SurfaceCache computes surface cost from dimensions and bytes per pixel. Its per-image cache tracks entries, locks, placeholders, decoded state and expiration. The documented factor-of-two mode activates when surface count exceeds a preference threshold plus native-size variants. It favors power-of-two downscaled variants to reduce memory use and CPU time spent decoding when sites request many sizes.

Implications:
- Do not simply shrink the cache globally. That may increase repeated image decode and allocation.
- Audit the iOS preference values and memory-pressure eviction behavior before changing limits.
- Live video frames are not automatically ImageLib SurfaceCache entries. This finding is relevant to webpage images and surfaces, not proof of the live player's frame cache behavior.

## 2. Shared surfaces use explicit cross-process lifetime management

`SourceSurfaceSharedData` allocates page-aligned shared memory, can share it with the GPU process, tracks mappings and handles, and can reallocate a handle after sharing has closed. Reallocation copies the surface data and preserves an old mapping while active readers remain.

This is a correctness-oriented lifecycle. Avoid changing handle close/reallocation semantics without tracing all producer/consumer ownership transitions.

## 3. Shared-surface wrappers have memory-pressure unmapping support

On supported configurations, large shared-surface wrappers can be tracked for expiration. When unmapped and later needed, the wrapper maps the shared-memory handle again. The code explicitly notes that unmapping may occur before the next frame is rendered under low virtual-memory pressure.

This provides a memory-versus-remap tradeoff. Aggressively lowering the threshold or expiring mappings more often may cause repeated map/unmap work and stalls; disabling it may retain too much virtual/physical memory. iOS 15/16 runtime behavior and pref values must be checked before proposing a change.

## 4. Image memory reporting is available, but it is not a free per-frame metric

The image memory reporter aggregates used/unused raster and vector surfaces, decoded heap/non-heap/unknown bytes, shared-surface references and external handles. It can request shared-surface reports from the compositor manager.

This is suitable for bounded diagnostic snapshots, not continuous polling during playback.

## 5. Cache keys preserve security and correctness boundaries

`ImageCacheKey` includes the initial URI, CORS mode, loader/partition principals, controlled-document token and docshell app type. Do not weaken or merge cache keys as a performance shortcut; that can break origin isolation, service-worker behavior or loading policy.

## 6. Important distinction: image cache versus video frame pipeline

The audited ImageLib cache and SourceSurface shared-memory classes do not prove how the live webpage's video frames are queued or retained. Native VideoToolbox frames, WebCodecs VideoFrames, Canvas surfaces, WebGL textures and WebRender external images have distinct ownership and eviction paths.

The next audit must inspect:
- VideoData / VideoQueue retention and frame recycling;
- ImageContainer and ImageBridge frame lifetime;
- RemoteTextureMap / WebRender external-image lifetime;
- IOSurface/CVPixelBuffer retain-release and pool reuse;
- WebGL texture storage reallocation versus subimage updates;
- compositor fences and delayed release.

Do not apply ImageLib cache tuning to video without this mapping.

## Optimization decision

No code patch is proposed.

Potential evidence-gated targets:
1. Repeated allocation/reallocation of same-size Canvas/WebGL textures.
2. Shared-surface handle reallocation/copy frequency.
3. Surface-cache eviction/redecode churn on old devices.
4. Excessive decoded image memory retained by background tabs.
5. GPU external-image/IOSurface lifetime extending beyond actual use.

Do not:
- indiscriminately lower image cache limits;
- shorten all surface expiration timers;
- disable shared memory or IOSurface sharing;
- unmap active surfaces;
- weaken cache partition keys;
- introduce continuous memory-report polling.

## Validation status

- Exact pinned source inspected: yes.
- Image cache and shared-surface lifecycle documented: yes.
- Video frame retention pipeline fully audited: no.
- Performance bottleneck demonstrated: no.
- Patch implemented: no.
- Build/device validation: not applicable.
- Thermal/power improvement measured: no.
