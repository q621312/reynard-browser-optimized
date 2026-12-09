# Canvas/WebGL Live-Video Upload Audit 01

## Scope and pinned source

This audit follows the live-page path observed by the project owner: the player exposes a `#CanvasPlayer canvas` and reports a WebGL/WebGL2 context. It does not assume that the canvas itself identifies the decoder or the upload route.

Pinned Gecko source:
- Repository: `mozilla-firefox/firefox`
- Revision: `33d569888c777e03a147c8318550602589eca55d`
- Release tag: `FIREFOX_161_0_1_RELEASE`

Relevant source files:
- `dom/canvas/ClientWebGLContext.cpp`
- `dom/canvas/TexUnpackBlob.cpp`
- `dom/canvas/WebGLContext.cpp`
- `dom/canvas/CanvasRenderingContext2D.cpp`
- `gfx/gl/GLBlitHelper.cpp`
- `gfx/layers/client/TextureClient.cpp`
- `gfx/layers/opengl/MacIOSurfaceTextureHostOGL.cpp`

## Findings

### 1. WebGL texture upload has two materially different paths

`ClientWebGLContext::TexImage()` constructs a `TexUnpackBlobDesc` from the DOM source. For a surface descriptor, it attempts the DOM/GPU-copy upload path unless the preference `webgl_disable_DOM_blit_uploads()` disables it or the source descriptor is unsupported.

The upload helper's `TexUnpackSurface::AllowBlitSd()` rejects GPU blit for specific constraints, including:
- depth other than 1 or non-zero z offset;
- non-zero `UNPACK_SKIP_*`;
- alpha-premultiplication mismatch when conversion is disallowed;
- source/destination color-space mismatch;
- unsupported unpack type/format or non-renderable RGB/sRGB format;
- non-2D texture target where the caller does not allow 3D.

If allowed, `BlitSd()` attaches the destination texture to a framebuffer and calls `GLBlitHelper::BlitSdToFramebuffer()`.

### 2. Canvas-to-WebGL can fall back to CPU pixel mapping

For `SurfaceDescriptorCanvasSurface`, `TexUnpackSurface::TexOrSubImage()` asks `CanvasManagerParent::GetCanvasSurface()` for the canvas surface and, when allowed, an exportable descriptor. If the descriptor is not an RGB buffer and the GPU blit succeeds, the function returns immediately.

If that path is unavailable or fails, the code obtains `data->GetDataSurface()`, maps it for READ, performs any required pixel conversion, and finally calls `DoTexOrSubImage()` with the CPU-side pixel pointer. This is a concrete CPU read/map + texture-upload fallback candidate for a canvas player that copies each video frame into a canvas and then uploads that canvas into WebGL.

This does **not** prove the user's live page takes the fallback. The page could instead upload an HTMLVideoElement directly, use WebCodecs/VideoFrame, render through another route, or retain textures without a full canvas readback.

### 3. Native video-frame upload is not identical to Canvas upload

The WebGL source handling includes remote-decoder descriptors and a GPU-copy fast path. When a remote decoder descriptor is not supported/uploadable, the code can fall back to obtaining source bytes/surfaces. The Canvas2D `drawImage(HTMLVideoElement)` path also has a descriptor-oriented fast path only when the accelerated/recording conditions are met; its own comments and platform guards show that this is conditional.

Do not globally force the video descriptor path or assume it is safe for every decoder, compositor, or software-decoded frame.

### 4. iOS/macOS surface blit support exists, but must be validated for the actual device path

`GLBlitHelper::BlitSdToFramebuffer()` has a `SurfaceDescriptorMacIOSurface` case under `XP_MACOSX`. It looks up the IOSurface and calls `BlitImage()`. The Gecko layer also has a MacIOSurface texture-host path into WebRender.

This establishes a possible IOSurface/GPU route in the source, not proof that an iOS build's live WebGL player exports a compatible descriptor or that every iOS GL context uses it. The actual iOS build configuration, surface descriptor type, compositor backend, format, alpha mode, color space, and blit result must be measured.

### 5. WebGL presentation can independently incur readback

In `WebGLContext::PushRemoteTexture()`, if a swap-chain surface cannot be serialized, the code allocates a buffer texture and snapshots the framebuffer with `SnapshotInto()`; that path calls `glReadPixels`. This is a separate presentation/readback path from the DOM source upload. It should only be considered relevant if the live canvas uses this remote-texture presentation route.

## Optimization decision

Do not change frame rate, disable WebGL acceleration, force software images, or force GPU blits globally.

The first safe optimization target is to **preserve an already-compatible GPU surface descriptor and avoid converting it to a CPU DataSourceSurface** when the source, destination format, alpha state, color space, and iOS GL backend permit the existing blit path. Any code change must retain the current CPU fallback for unsupported formats and software surfaces.

Before changing production code, collect low-overhead, opt-in evidence for:
1. source type passed to WebGL upload (CanvasSurface, MacIOSurface/remote decoder, external image, or CPU bytes);
2. whether `AllowBlitSd()` rejects the upload and the reason;
3. whether `BlitSd()` succeeds or falls back;
4. whether the CPU surface map/conversion branch runs;
5. compositor backend and actual surface format;
6. frame time, dropped frames, CPU utilization, memory, and thermal behavior.

Diagnostics must be opt-in and aggregate counters at upload/batch boundaries. Do not add per-frame logging to the normal release path.

## Reproduction and validation plan

Use the same live stream, resolution, browser settings, and network on the target iPhone and desktop Chrome. In the page console, record:
- canvas dimensions and WebGL version/context attributes;
- whether the player has an HTMLVideoElement, WebCodecs/VideoFrame, or only canvas/WebGL objects;
- canvas update cadence and WebGL upload call cadence, using temporary page-side instrumentation only;
- CPU/GPU utilization and frame pacing where available.

Then compare an instrumented diagnostic build with the unmodified build. A candidate patch is acceptable only if it:
- avoids a demonstrated CPU readback/copy on the actual iOS route;
- preserves visual quality, frame rate, input responsiveness, and fallback correctness;
- does not increase memory retention or IOSurface lifetime;
- builds on the pinned Gecko revision and passes iOS 15/16 device testing.

## External corroboration

Mozilla's WebGL performance issue reports document that some canvas/bitmap upload routes can take a CPU readback path while video-element uploads may take a GPU-resident fast path. These reports support treating the paths separately; they do not establish the behavior of this specific iOS player.
