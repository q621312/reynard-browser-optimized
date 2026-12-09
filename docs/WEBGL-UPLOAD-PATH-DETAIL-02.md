# Canvas / WebGL Upload Path — Source Audit 02

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `dom/canvas/WebGLTextureUpload.cpp`
  - `dom/canvas/TexUnpackBlob.cpp`
  - `dom/base/TimeoutManager.cpp`
  - `js/src/gc/GC.cpp` (initial structural review only)

## Confirmed Canvas/WebGL upload branches

### 1. Source extraction can preserve a shared descriptor

In `WebGLTextureUpload.cpp`, `FromSurfaceFromElementResult()` first checks for a `layers::Image` descriptor. If it has no descriptor but exposes a `SourceSurface`, it attempts to preserve a Canvas recording surface descriptor to avoid cross-process synchronization and CPU readback. It then tries `SharedSurfacesChild::Share()` for shareable surfaces.

If no descriptor is available, the code may call `GetDataSurface()`. Therefore, the source extraction stage can already force a data-surface path before the WebGL upload method is reached.

### 2. CanvasSurface descriptor fast path is conditional

In `TexUnpackSurface::TexOrSubImage()`, a `SurfaceDescriptorCanvasSurface` is resolved through `CanvasManagerParent::GetCanvasSurface()`. The code asks for an export descriptor only if `AllowBlitSd()` says the GPU-copy path is eligible.

If a non-RGB export descriptor is returned and `BlitSd()` succeeds, the method returns immediately. If not, it falls back to `data->GetDataSurface()`, followed by a CPU surface map and texture upload.

This is a concrete potential CPU readback/copy path for Canvas-to-WebGL. It is not proof that the user's specific live player hits this branch.

### 3. GPU blit eligibility has explicit constraints

`BlitPreventReason()` rejects the GPU-copy fast path for cases including:
- depth other than one or nonzero z offset;
- nonzero `UNPACK_SKIP_*`;
- alpha-premultiplication mismatch when conversion is disallowed;
- color-space mismatch;
- unsupported format/type combinations (for example non-UNSIGNED_BYTE);
- non-renderable RGB/sRGB formats;
- non-2D texture targets when the caller disallows 3D.

When requested, Gecko emits a performance warning that the GPU-copy fast path was missed and reports the reason. This warning is generated on the failure path, not a per-frame diagnostic counter.

### 4. Blit failure can fall back, depending on caller

`BlitSd()` attaches the destination texture to a framebuffer, checks framebuffer completeness, and calls `BlitSdToFramebuffer()`. With `allowFallback=true`, attachment, completeness or blit failure returns false so the caller can attempt the CPU fallback. Other callers may treat failure as an unexpected condition.

### 5. CPU fallback has identifiable costs

The fallback:
- obtains a `DataSourceSurface` via `GetDataSurface()`;
- maps it with `ScopedMap(READ)`;
- computes source/destination stride and format;
- calls `ConvertIfNeeded()` if format, alpha premultiplication, orientation, stride or color space differs;
- `ConvertIfNeeded()` allocates a destination buffer with `calloc` and converts the full image;
- finally calls `DoTexOrSubImage()` to upload pixels to GL.

This makes the most important optimization question conditional: can the actual player keep a shareable descriptor, satisfy the blit constraints and avoid the CPU fallback without changing web-visible semantics?

### 6. Remote decoder direct-upload is a distinct path

The `SurfaceDescriptorRemoteDecoder` direct-upload branch resolves a `TextureHost`, obtains its actual descriptor, verifies the descriptor type is uploadable, checks blit eligibility and calls `BlitSd()`. It is separate from CanvasSurface and should not be treated as evidence that ordinary Canvas uploads are zero-copy.

## Background JavaScript scheduling — initial finding

In `TimeoutManager.cpp`, Gecko already has foreground/background timeout execution budgets and a background throttling mechanism. A window/worker playing audio is considered active by `IsActive()`, so it does not follow the ordinary inactive timeout-budget path. Worker throttling has a separate preference gate.

Implications:
- Do not add a broad extra timer throttle before auditing the existing prefs and media/audio exceptions.
- Aggressive background throttling could break audio pages, live media, PiP or sites that depend on timers.
- The next audit must inspect the actual preference defaults for the iOS build, the event-loop/task scheduling paths, requestAnimationFrame and video-frame callbacks, and background-tab visibility transitions.

## Optimization decision

No code patch is proposed in this audit. The next step is to identify the real player API path and collect low-overhead, opt-in aggregated evidence. Only if the user's page demonstrably falls into a costly fallback should a narrowly scoped optimization be designed.

Do not:
- force GPU blits outside WebGL semantic constraints;
- skip color/alpha/origin conversions;
- disable CPU fallback;
- add per-frame logs;
- cap the live stream to 30 fps;
- claim a thermal improvement from source inspection alone.

## Validation status

- Exact pinned source inspected: yes.
- Branch behavior documented: yes.
- Patch implemented: no.
- Patch application/build/device test: not applicable yet.
- Thermal/power improvement measured: no.
