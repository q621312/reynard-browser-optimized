# iOS VideoToolbox Frame Copy and IOSurface Consumer Audit 01

Date: 2026-12-09  
Repository under development: `q621312/reynard-browser-optimized`  
Target Gecko source: `mozilla-firefox/firefox`  
Pinned Gecko ref: `33d569888c777e03a147c8318550602589eca55d` (`FIREFOX_161_0_1_RELEASE`)

## Scope

This audit follows the iOS native VideoToolbox decode output into Gecko's image/compositor path and checks whether the IOSurface-backed alternative can actually be consumed by the pinned iOS build. It also checks how the existing Reynard "Force Hardware Video Decoding" setting interacts with iOS 15/16.

Source audit only. No patch was changed, no build was run, and no device thermal measurement was performed.

## 1. Native AppleVTDecoder currently selects copied software images on UIKit

In pinned `dom/media/platforms/apple/AppleVTDecoder.cpp`, the `AppleVTDecoder` constructor initializes:

- Under `#ifdef MOZ_WIDGET_UIKIT`: `mUseSoftwareImages(true)`.
- In the non-UIKit branch: software images are selected only when the compositor is absent or reports the SOFTWARE WebRender compositor.

In `AppleVTDecoder::OutputFrame()`, the `mUseSoftwareImages == true` branch:

1. obtains the VideoToolbox `CVPixelBuffer` dimensions and planes;
2. calls `CVPixelBufferLockBaseAddress(..., kCVPixelBufferLock_ReadOnly)`;
3. obtains Y, Cb, and Cr plane pointers and strides;
4. constructs Gecko's `VideoData::YCbCrBuffer`;
5. calls `VideoData::CreateAndCopyData()`;
6. unlocks the pixel buffer.

This is a CPU-visible plane-copy path from the VideoToolbox output into Gecko-owned image storage. It is distinct from whether VideoToolbox itself used a hardware decoder. A hardware-decoded frame can still incur this post-decode CPU copy.

The alternate branch attaches color/HDR metadata to the pixel buffer, obtains its IOSurface, wraps it in `MacIOSurface`, creates `MacIOSurfaceImage`, and calls `VideoData::CreateFromImage()`. This avoids the explicit Y/Cb/Cr plane copy in this function, but only helps if the downstream compositor/texture host can import and consume that IOSurface correctly.

## 2. Why simply changing UIKit to the IOSurface branch is unsafe

The pinned tree contains MacIOSurface image and texture classes, and the relevant files are compiled for the `uikit` toolkit in `gfx/layers/moz.build`. The existence of those classes alone does not establish that the iOS compositor can import the descriptor.

The decisive host-side gate is in `gfx/layers/opengl/TextureHostOGL.cpp`:

- `SurfaceDescriptorMacIOSurface` is handled inside `#ifdef XP_MACOSX`.
- On UIKit, `XP_MACOSX` is not defined, so that import case is not compiled into `CreateTextureHostOGL()`.
- `gfx/layers/composite/TextureHost.cpp` dispatches a MacIOSurface descriptor to `CreateTextureHostOGL()`, but the UIKit OGL factory has no matching MacIOSurface case and falls through to its unsupported-descriptor path.

Therefore the iOS target does not have the same MacIOSurface TextureHost import route as macOS in this pinned configuration. The current `mUseSoftwareImages(true)` UIKit choice is consistent with that limitation.

**Do not remove the UIKit software-image selection or force `mUseSoftwareImages=false` as a thermal optimization.** It risks unsupported texture-host creation, black video, decoder/compositor failures, or fallback behavior that is worse than the current path. A safe IOSurface route would require a real UIKit-compatible producer/consumer implementation and synchronization/lifetime handling, not a one-line toggle.

## 3. What the WebGL VideoFrame upload path does—and does not prove

Pinned `dom/canvas/WebGLTextureUpload.cpp`:

- `FromVideoFrame()` calls `nsLayoutUtils::SurfaceFromVideoFrame()`.
- `SurfaceFromVideoFrame()` retains the underlying `layers::Image` as `mLayersImage` when the VideoFrame's visible rect and display size can be represented without materializing a new surface.
- If cropping/scaling is required and the caller does not allow uncropped/ unscaled input, it calls `layersImage->GetAsSourceSurface()`, creates a new DrawTarget, draws/scales into it, and snapshots the result. This is an additional image materialization/conversion path.
- The default WebGL surface flags must be considered when deciding whether the crop/scale branch is reachable; the mere presence of a VideoFrame does not prove a copy.

Then `FromSurfaceFromElementResult()` tries to carry a `SurfaceDescriptor` forward. If it cannot carry a descriptor, it may call `GetDataSurface()` on the source surface. If a descriptor is present, `ClientWebGLContext::TexImage()` evaluates whether that descriptor can use the GPU-copy fast path.

Important distinctions:

- The GPU-copy warning/fast path is for descriptor-backed uploads that reach the descriptor branch.
- A VideoFrame with a software-backed YCbCr image may not be equivalent to a RemoteDecoder GPU-video descriptor.
- A descriptor upload can still be rejected due to format, alpha, color-space, target, or uploadable-descriptor constraints.
- In the fallback branch, Gecko may obtain a source surface and convert it to a data surface before CPU upload.
- In the OOP WebGL path, Shmem-backed data may require a second Content→WebGLParent Shmem allocation and memcpy because the original RDD→Content Shmem cannot be forwarded through the next endpoint.

The source establishes possible extra copy/conversion paths. It does not establish that the user's particular live page uses WebCodecs VideoFrame, native HTMLVideoElement, MSE, or any specific descriptor type.

## 4. Existing force-hardware setting does not remove the UIKit image-copy path

The current Reynard patch `overrides/patches/dom/media/platforms/apple/AppleVTDecoder.zzz-force-hardware-toggle.patch`:

- reads `media.apple.hardware-video-decoding.force`;
- passes the value to `CreateDecoderSpecification(forceHardware)`;
- if a strict hardware session creation fails, retries with Gecko's default decoder selection;
- only builds the strict VideoToolbox specification when `__builtin_available(iOS 17.0, *)` succeeds; below iOS 17 it returns `nullptr`.

Consequences:

- On iOS 15/16, the current setting does not create a strict hardware-required VideoToolbox specification. It falls through to the OS/Gecko default selection behavior.
- On iOS 17+, it can request hardware decoding, with a fallback to default selection if the strict request fails.
- Neither mode changes `mUseSoftwareImages`; hardware decoder selection and post-decode image transport are independent.
- The app setting default currently reads `true`, but that must not be interpreted as proof that iOS 15/16 is forced to hardware decode.

The separate iOS 15/16 capability patch addresses a capability-probe false negative; it also does not alter frame transport.

## 5. Engineering decision

### No immediate source patch

Do not change `mUseSoftwareImages`, force IOSurface image output, alter pixel format, or rewrite the WebGL upload path at this point. The current UIKit MacIOSurface TextureHost import gate blocks the obvious one-line optimization.

### Higher-value next investigations

1. Trace the actual iOS build's compositor backend and the supported cross-process video descriptor types, including whether `SurfaceDescriptorGPUVideo/RemoteDecoder` is available for the specific iOS decoder path.
2. Trace `PlanarYCbCrImage` / `VideoData::CreateAndCopyData()` output through ImageContainer, TextureClient, and WebRender to determine whether the copied planes are subsequently uploaded as YUV planes or converted to RGB.
3. Inspect `VideoFrame` crop/visible-rect and color-conversion behavior in the WebCodecs path separately from native AppleVTDecoder.
4. Use the user's live page to identify the actual producer type and upload source before proposing any page-independent change.
5. If an iOS-compatible IOSurface path is ever proposed, it must include TextureHost import, WebRender/EAGL or compositor support, cross-process synchronization, frame lifetime, HDR/color metadata, and iOS 15/16 runtime coverage.

## Status

- UIKit AppleVTDecoder image-copy branch: **Audited**
- UIKit MacIOSurface TextureHost import availability: **Audited; macOS-only factory gate found**
- WebGL VideoFrame surface materialization conditions: **Audited**
- Reynard force-hardware setting vs iOS 15/16: **Audited**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## Pinned source files

- `dom/media/platforms/apple/AppleVTDecoder.cpp`
- `dom/canvas/WebGLTextureUpload.cpp`
- `dom/canvas/ClientWebGLContext.cpp`
- `dom/canvas/TexUnpackBlob.cpp`
- `layout/base/nsLayoutUtils.cpp`
- `gfx/layers/MacIOSurfaceImage.cpp`
- `gfx/layers/moz.build`
- `gfx/layers/composite/TextureHost.cpp`
- `gfx/layers/opengl/TextureHostOGL.cpp`
- `overrides/patches/dom/media/platforms/apple/AppleVTDecoder.zzz-force-hardware-toggle.patch`
- `overrides/app-patches/0008-video-decoder-setting.patch`


## 6. Where the copied YUV planes go on the UIKit path

A follow-up trace of `VideoData::CreateAndCopyData()`, `ImageContainer`, `SharedPlanarYCbCrImage`, and WebRender's buffer texture host clarifies that the CPU copy is not necessarily followed by a CPU RGB conversion.

### Image allocation choice

In `dom/media/MediaData.cpp`, the special `MacIOSurfaceImage::SetData()` path inside `VideoData::CreateAndCopyData()` is guarded by `#if XP_MACOSX`, not `MOZ_WIDGET_UIKIT`. It is therefore not selected for the iOS/UIKit target.

UIKit falls through to `ImageContainer::CreatePlanarYCbCrImage()`. That factory:

- creates `SharedPlanarYCbCrImage` when an `ImageClientSingle` is available;
- also creates `SharedPlanarYCbCrImage` when a recycle allocator is available;
- otherwise creates a `RecyclingPlanarYCbCrImage` backed by the image factory and `BufferRecycleBin`.

The exact choice depends on the runtime ImageContainer configuration. Do not assume every iOS playback session uses the same branch without runtime confirmation.

### SharedPlanarYCbCrImage branch

When the shared-image branch is used:

1. `VideoData::CreateAndCopyData()` calls `PlanarYCbCrImage::CopyData()`.
2. `SharedPlanarYCbCrImage::CopyData()` creates/reuses a YCbCr TextureClient buffer.
3. `UpdateYCbCrTextureClient()` copies the decoded Y, Cb, and Cr plane data into that texture buffer.
4. The image retains the TextureClient and its mapped plane pointers; it does not first create a separate full-size RGB surface.

This is still a real CPU-side copy from the VideoToolbox pixel-buffer planes into Gecko's TextureClient storage. It is not zero-copy, but it can avoid a second full RGB materialization.

### WebRender consumption

For a YCbCr BufferDescriptor:

- `BufferTextureHost::NumSubTextures()` returns 3.
- `BufferTextureHost::PushResourceUpdates()` registers separate Y, Cb, and Cr image descriptors/keys.
- `RenderBufferTextureHost` wraps the underlying Y/Cb/Cr planes as data surfaces and exposes them as three planes.
- WebRender can consume the planes as external image data and perform color conversion during GPU composition, rather than requiring an intermediate CPU RGBA conversion in this path.

The RenderBufferTextureHost wrapping/mapping operations do not themselves prove an extra pixel copy; they can expose views over the existing backing buffer. GPU upload/composition still consumes memory bandwidth and synchronization.

### Alternative RecyclingPlanarYCbCrImage branch

If the ImageContainer does not use the shared/recycle-allocator TextureClient path, `RecyclingPlanarYCbCrImage::CopyData()` allocates/reuses a CPU buffer and copies the Y, Cb, and Cr planes into it. A later compositor handoff may then need its own TextureClient/shmem upload. Whether this branch is reached in the user's iOS runtime must be measured or traced from the actual ImageContainer configuration.

### Updated interpretation

For the native UIKit AppleVTDecoder path, the proven cost is at least one CPU-visible copy of decoded YUV planes into Gecko-owned storage. The downstream shared YCbCr path can preserve planar YUV and avoid CPU RGB conversion, but the precise backing allocation path is runtime-dependent.

Do not describe the entire pipeline as "two CPU copies" or "YUV-to-RGB on CPU" without evidence that the fallback RecyclingPlanarYCbCrImage or `GetAsSourceSurface()` conversion path is actually used. The WebGL VideoFrame upload route can independently call `PlanarYCbCrImage::GetAsSourceSurface()`, which performs YCbCr→RGB conversion into a new DataSourceSurface; that is a separate consumer path and should not be conflated with ordinary video composition.

## 7. Updated implementation priority

The first practical investigation is no longer "turn off software images." It is:

1. Identify whether the user's live playback is native HTMLMediaElement or WebCodecs.
2. For native HTMLMediaElement, confirm the ImageContainer branch (SharedPlanarYCbCrImage vs RecyclingPlanarYCbCrImage) and WebRender compositor backend.
3. Check whether the live page also reads the decoded frames through WebGL/VideoFrame APIs, which may trigger a separate YUV→RGB surface conversion.
4. If SharedPlanarYCbCrImage is used, investigate whether the VideoToolbox-to-TextureClient copy is the only CPU copy and whether a safe UIKit-compatible IOSurface/RemoteDecoder texture import can be implemented without changing color, frame cadence, or resource lifetime.
5. Keep any IOSurface zero-copy proposal as a separate architecture project, not a quick toggle.

