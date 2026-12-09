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



## 8. WebCodecs VideoFrame → WebGL: exact readback decision points

A deeper trace of the pinned Gecko implementation identifies two materially different upload paths.

### 8.1 The WebGL caller does not opt into uncropped/unscaled VideoFrame input

In `dom/canvas/WebGLTextureUpload.cpp`, `kDefaultSurfaceFromElementFlags` includes:

- `SFE_WANT_FIRST_FRAME_IF_IMAGE`
- `SFE_USE_ELEMENT_SIZE_IF_VECTOR`
- `SFE_EXACT_SIZE_SURFACE`
- `SFE_ALLOW_NON_PREMULT`

It does **not** include `SFE_ALLOW_UNCROPPED_UNSCALED`.

Consequently, `FromVideoFrame()` calls `nsLayoutUtils::SurfaceFromVideoFrame()` with flags that require Gecko to materialize a surface whenever the VideoFrame has a non-full visible rect or a display size different from its coded size.

The relevant branch calls `layersImage->GetAsSourceSurface()`, allocates a display-size `B8G8R8A8` DrawTarget, draws the visible rect into it, and snapshots the result. This is an explicit readback/materialization boundary for GPU-backed images, and an explicit YUV-to-RGB conversion boundary for planar YCbCr images.

This is a strong source-level candidate for avoidable CPU/GPU transfer when the page repeatedly uploads VideoFrames with crop/padding or display-aspect metadata. It is not proof that the user's player produces such frames.

### 8.2 Exact-size VideoFrames preserve the Image and its descriptor

If:

- `visibleRect` exactly equals the coded rectangle; and
- `displaySize == codedSize`;

then `SurfaceFromVideoFrame()` retains the original `layers::Image` in `SurfaceFromElementResult::mLayersImage`.

`FromSurfaceFromElementResult()` then tries `layersImage->GetDesc()` before asking for a source surface. If a descriptor is available, it carries the descriptor to `TexUnpackSurface`.

For `GPUVideoImage`, `GetDesc()` returns its `SurfaceDescriptorGPUVideo`. Its `GetAsSourceSurface()` implementation instead calls the GPU video surface manager's `Readback()`, caching the result weakly. Thus the descriptor path can avoid this readback; the surface path explicitly requests it.

### 8.3 GPUVideoImage is represented to WebCodecs as BGRX

Pinned `dom/media/ImagePixelFormat.cpp` maps `ImageFormat::GPU_VIDEO` to `ImagePixelFormat::BGRX`, with the source comment explaining that this process reads a remote image back as RGB. `GPUVideoTextureData::FillInfo()` likewise reports `B8G8R8X8`.

This format reporting is metadata for the WebCodecs VideoFrame API; it does not mean the GPU-resident frame was already copied to CPU memory. The actual readback occurs only when a consumer calls `GetAsSourceSurface()` / the manager's `Readback()`.

### 8.4 Descriptor handling has distinct direct-upload and readback branches

In `TexUnpackBlob.cpp`:

- A `SurfaceDescriptorGPUVideo` carrying a RemoteDecoder descriptor can be recognized as a direct-upload descriptor. The direct branch looks up the texture through `VideoBridgeParent`, obtains the host's actual descriptor, checks `IsUploadableSdType()` and `AllowBlitSd()`, then calls `BlitSd()`. If all gates pass, it returns without entering the CPU surface mapping/upload code.
- The ordinary RemoteDecoderBuffer branch instead calls `TextureHost::GetAsSurface()`, then proceeds through DataSourceSurface mapping and GL upload. This is a readback-oriented path.
- The generic descriptor fast path similarly requires the WebGL context to accept the descriptor type and all blit constraints. Otherwise a backup source surface or data surface is used.

The remote WebGL context's uploadable descriptor list is platform/backend-specific. In the pinned source, MacIOSurface is enabled only for `kIsMacOS`; that does not establish an iOS IOSurface upload path. The actual iOS GL backend and descriptor type must be checked at runtime/build configuration. Do not assume that a GPUVideo descriptor automatically reaches the direct-upload branch on iOS.

### 8.5 What this means for the live-video investigation

The page's WebGL2 canvas alone still does not establish its producer. If it uses WebCodecs, the most useful page/runtime facts are:

- whether `VideoFrame.codedWidth/codedHeight`, `visibleRect`, and `displayWidth/displayHeight` differ;
- whether the decoder returns a GPUVideoImage or a CPU-backed PlanarYCbCrImage;
- whether each `texImage2D(frame)` / `texSubImage2D(frame)` reaches the descriptor direct-upload path, the RemoteDecoderBuffer readback path, or the cropped/scaled SourceSurface path;
- whether the same WebGL texture is reused with `texSubImage2D`, or new storage is repeatedly allocated with `texImage2D`.

The browser cannot safely change a page's texture allocation policy or close VideoFrames on its behalf. Frame ownership and page queue behavior remain application responsibilities.

### 8.6 Safe optimization candidate—not yet a patch

A future narrowly scoped optimization could preserve GPUVideo descriptors and pass the VideoFrame visible/crop rectangle into the WebGL blit operation, avoiding a full readback solely to crop/scale. This requires proving:

- the iOS target's actual descriptor type is importable by its WebGL backend;
- the GPU blit supports the required source rectangle, scaling, target format, color range/space, HDR and alpha semantics;
- texture state and WebGL unpack rules remain correct;
- the descriptor and VideoFrame remain alive until the asynchronous GPU upload completes;
- unsupported formats and backends retain the existing safe fallback.

The current code does not justify adding `SFE_ALLOW_UNCROPPED_UNSCALED` alone: the downstream WebGL upload code must correctly honor `mCropRect` and display scaling, or it could upload padded/incorrect pixels.

## 9. Updated status

- VideoFrame crop/scale readback boundary: **Audited**
- GPUVideoImage descriptor vs Readback behavior: **Audited**
- GPUVideo WebCodecs format reporting: **Audited**
- RemoteDecoder direct-upload vs readback branches: **Audited**
- iOS direct-upload backend availability: **Not yet proven**
- User's actual player producer and descriptor path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**


## 10. Corrected iOS backend conclusion: EAGL is not EGL/ANGLE

A final platform-configuration check resolves the earlier open question about whether the pinned iOS build can use the generic MacIOSurface/WebGL direct-upload path.

### 10.1 iOS selects EAGL, not EGL

In `gfx/gl/moz.build`:

- `MOZ_WIDGET_TOOLKIT == "uikit"` selects `gl_provider = "EAGL"`.
- The EAGL provider compiles `GLContextProviderEAGL.mm`.
- `GLContextEAGL::GetPreferredMacIOSurfaceTextureTarget()` returns `GL_TEXTURE_2D`, because OpenGL ES on iOS does not have `GL_TEXTURE_RECTANGLE_ARB`.

The EGL/ANGLE helper `GLContextEGL::GetBindToTextureTargetANGLE()` and its `EGL_ANGLE_iosurface_client_buffer` extension path are not the selected iOS provider in this configuration. The existence of EGL/ANGLE IOSurface support elsewhere in Gecko must not be used as evidence that the EAGL iOS build can use it.

### 10.2 The pinned MacIOSurface GL binding implementation is macOS-only

In `build/moz.configure/init.configure`:

- `XP_MACOSX` is defined only when `target.os == "OSX"`.
- `XP_IOS` is defined when `target.os == "iOS"`.

In `gfx/2d/MacIOSurface.cpp`, `MacIOSurface::BindTexImage()` has its implementation inside `#ifdef XP_MACOSX`; the non-macOS branch is `MOZ_CRASH("unimplemented")`.

Thus the pinned source does not provide a working EAGL implementation of this MacIOSurface-to-GL binding function for an iOS target. The EAGL texture target helper alone does not complete the import path.

### 10.3 The ordinary OGL TextureHost and remote WebGL whitelist also exclude iOS MacIOSurface

Two additional gates agree with this:

- `gfx/layers/opengl/TextureHostOGL.cpp` creates `MacIOSurfaceTextureHostOGL` for `SurfaceDescriptorMacIOSurface` only under `#ifdef XP_MACOSX`.
- `WebGLContext::IsUploadableSdType()` permits `SurfaceDescriptorMacIOSurface` only when `kIsMacOS` is true. For a remote WebGL context on iOS, this descriptor is not in the uploadable-type whitelist.

The generic `RemoteDecoderDirectUpload` branch in `TexUnpackBlob.cpp` does not override those backend gates. If a remote decoder supplies a MacIOSurface host descriptor to the iOS WebGL context, the host descriptor fails the uploadability check; it cannot be assumed to complete a direct GPU blit.

### 10.4 Consequence for the native iOS VideoToolbox path

The earlier decoder audit showed that UIKit initializes `AppleVTDecoder::mUseSoftwareImages` to `true`. The decoder therefore emits copied YCbCr image data rather than selecting the MacIOSurface image branch.

These independent source gates are consistent:

1. UIKit AppleVTDecoder chooses software-image/YCbCr output.
2. iOS GL provider is EAGL.
3. MacIOSurface::BindTexImage has no iOS implementation in this pinned revision.
4. OGL MacIOSurface TextureHost import is macOS-only.
5. Remote WebGL does not whitelist MacIOSurface descriptors on iOS.

This is stronger than saying that iOS direct upload is merely unverified: **the obvious MacIOSurface → WebGL direct-upload route is not implemented for the pinned iOS target.** It does not prove that every possible iOS GPUVideo descriptor is CPU-backed; other descriptor types and in-process paths must still be traced separately.

### 10.5 Architecture required before proposing an iOS zero-copy patch

A valid implementation would need a coordinated iOS-specific path:

- a real EAGL-compatible IOSurface-to-texture import implementation (or a Metal-native equivalent);
- a producer that can emit an IOSurface-backed image on UIKit without first copying YCbCr planes;
- a TextureHost/RenderTextureHost path that imports the descriptor in the correct process and backend;
- explicit WebGL remote-context descriptor allowlisting and a correct GPU blit implementation if WebGL VideoFrame upload is in scope;
- synchronization/fences, texture lifetime, frame recycling, color range/space, HDR metadata and unsupported-format fallbacks;
- deployment validation on iOS 15 and 16 devices, not only simulator.

This is a multi-layer architecture change, not a safe one-line performance toggle.

## 11. Revised status

- iOS GL provider selection: **Audited — EAGL**
- XP_MACOSX vs XP_IOS build definitions: **Audited**
- MacIOSurface::BindTexImage iOS implementation: **Audited — absent in pinned revision**
- OGL MacIOSurface TextureHost import on iOS: **Audited — macOS-only**
- Remote WebGL MacIOSurface descriptor whitelist on iOS: **Audited — excluded**
- Native AppleVTDecoder iOS output: **Audited — software-image/YCbCr copy path**
- Generic GPUVideo direct-upload code: **Audited; does not establish iOS support**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 12. YCbCr VideoFrame → WebGL: iOS-compatible buffer upload path

The next trace identifies an important alternative to the unavailable iOS MacIOSurface direct-import route. A PlanarYCbCrImage can expose a SurfaceDescriptorBuffer, and Gecko has a dedicated GPU shader upload path for that descriptor.

### 12.1 How the image exposes its TextureClient descriptor

- Image::GetDesc() delegates to GetDescFromTexClient().
- GetDescFromTexClient() calls TextureClient::ToSurfaceDescriptor().
- SharedPlanarYCbCrImage::GetTextureClient() returns its retained mTextureClient.
- SharedPlanarYCbCrImage::CopyData() writes the Y/Cb/Cr plane data into that TextureClient using UpdateYCbCrTextureClient().

The image descriptor is therefore backed by the YCbCr TextureClient storage. The copy from the decoder's source planes into this TextureClient remains a CPU-visible copy on the native UIKit software-image route.

### 12.2 WebGL recognizes SurfaceDescriptorBuffer and routes it through BlitSd

The WebGL remote-context uploadable descriptor mask allows SurfaceDescriptorBuffer on all platforms.

In TexUnpackSurface::TexOrSubImage(), a non-RGB Buffer descriptor can reach the generic AllowBlitSd() + BlitSd() branch. BlitSd() attaches the destination WebGL texture to a framebuffer and calls GLBlitHelper::BlitSdToFramebuffer().

For SurfaceDescriptorBuffer, BlitSdToFramebuffer() calls PlanarYCbCrData::From(), then BlitPlanarYCbCr().

This is materially different from GPUVideoImage::GetAsSourceSurface() readback: the YCbCr buffer is consumed as planar data by a GPU shader path, not first converted to a CPU RGB DataSourceSurface.

### 12.3 Per-frame GPU upload cost and texture reuse

GLBlitHelper::BlitPlanarYCbCr():

- lazily creates three GL texture names in mYuvUploads[3];
- retains/reuses those textures across calls;
- reallocates texture storage with glTexImage2D only when the Y and UV plane dimensions change;
- uploads Y, Cb, and Cr separately with three glTexSubImage2D calls;
- draws a shader using kFragConvert_ColorMatrix to perform YUV color conversion on the GPU.

Consequences:

- This path does not imply a per-frame CPU YUV→RGB conversion.
- It does still perform per-frame CPU-memory-to-GPU texture uploads for the three planes.
- It does not allocate three new GL texture objects every frame; the texture objects and storage are reused while dimensions remain stable.
- Upload bandwidth and synchronization may still be substantial for high-resolution/high-frame-rate streams.

### 12.4 Updated likely iOS cost model (conditional on actual source image type)

If a WebGL-uploaded VideoFrame is backed by a SharedPlanarYCbCrImage whose descriptor is SurfaceDescriptorBuffer, the source-level path is:

1. VideoToolbox output Y/Cb/Cr planes are copied into the Gecko TextureClient by SharedPlanarYCbCrImage::CopyData().
2. The VideoFrame exposes that image/descriptor to FromSurfaceFromElementResult().
3. TexUnpackSurface routes the Buffer descriptor to BlitSd().
4. GLBlitHelper uploads Y/Cb/Cr into three reusable GL textures.
5. A GPU shader converts/composites those planes into the destination WebGL texture.

This is a CPU plane copy plus three GPU plane uploads, but not necessarily an intermediate CPU RGB readback. The exact source image type, descriptor, and runtime GL helper instance must be confirmed for the user's page before assigning this cost model to their live stream.

If the VideoFrame instead wraps a GPUVideoImage, the earlier GPUVideo descriptor/readback/direct-upload analysis applies; the two paths must not be conflated.

### 12.5 Narrow optimization opportunities

Potential future work, only after runtime confirmation:

- Avoid repeated CPU plane copies by reusing or directly sharing the producer's YCbCr storage where ownership and mutability permit. SharedPlanarYCbCrImage::AdoptData() explicitly asserts and returns NS_ERROR_NOT_IMPLEMENTED, so a safe adoption path does not currently exist there.
- Investigate whether the producer can supply a GPU-importable IOSurface in a format the iOS EAGL/WebRender path can consume. This is the larger missing architecture described in section 10.
- Preserve the existing three GL texture reuse behavior; do not replace it with per-frame allocation.
- Do not add a custom CPU YUV→RGB conversion or force the VideoFrame readback path.
- Measure bytes uploaded per frame, plane dimensions/strides, blit duration, and frame cadence using bounded profiling rather than per-frame logging.

## 13. Final revised status

- iOS EAGL vs EGL/ANGLE: **Audited**
- iOS MacIOSurface direct import for pinned target: **Not implemented in the relevant EAGL/WebGL path**
- SharedPlanarYCbCrImage → SurfaceDescriptorBuffer: **Audited**
- SurfaceDescriptorBuffer → GLBlitHelper YCbCr shader path: **Audited**
- Per-frame Y/Cb/Cr uploads and GL texture reuse: **Audited**
- Whether the user's live page uses this exact image/descriptor path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 14. YCbCr TextureClient allocation, copying and recycling: deeper call-chain result

This section resolves whether the native AppleVTDecoder YCbCr path allocates a fresh backing buffer for every frame.

### 14.1 Native AppleVTDecoder call chain

In the UIKit software-image branch, AppleVTDecoder constructs a PlanarYCbCr buffer from the locked CVPixelBuffer Y/Cb/Cr planes and calls VideoData::CreateAndCopyData().

In MediaData.cpp, that function:
- creates the PlanarYCbCrImage through ImageContainer::CreatePlanarYCbCrImage();
- calls VideoData::SetVideoDataToImage(..., true /* aCopyData */);
- the copy path calls PlanarYCbCrImage::CopyData().

For SharedPlanarYCbCrImage, CopyData() calls CreateEmptyBuffer() when the image does not yet own a TextureClient, then calls UpdateYCbCrTextureClient() to copy the source Y/Cb/Cr planes into the mapped TextureClient storage.

The AppleVTDecoder path therefore does not use the FFmpeg-specific preallocation call site found in FFmpegVideoDecoder.cpp. It enters through VideoData::CreateAndCopyData() and the ImageContainer image factory. Do not cite the FFmpeg preallocation call as proof that AppleVTDecoder preallocates its YCbCr destination.

### 14.2 TextureClient backing storage is recycled, not unconditionally reallocated per frame

SharedPlanarYCbCrImage::RecycleAllocator() obtains the ImageClient's TextureClient recycler and sets its maximum pooled-video count to 5 when initializing that recycler.

TextureClientRecycleAllocator::CreateOrRecycle():
- pops a pooled TextureClient when one is available;
- checks allocator IPC state and YCbCrTextureClientAllocationHelper::IsCompatible();
- calls RecycleTexture() for a compatible buffer;
- allocates a new TextureClient only when no compatible pooled client remains.

RecycleTextureClient() returns a client to the pool only when WillRecycle() is true, the allocator is not destroyed, and the pool is below its configured maximum. Otherwise the holder is released.

The allocator's compatibility check is strict. It compares:
- picture rect;
- Y and CbCr plane dimensions;
- Y and CbCr strides;
- YUV color space;
- color depth;
- stereo mode;
- chroma subsampling;
- transfer function.

A resolution/stride/color metadata change can therefore invalidate a pooled buffer and cause a new allocation. This is correctness-preserving; do not weaken compatibility checks to increase reuse.

### 14.3 Reuse does not eliminate the per-frame plane copy

A recycled TextureClient reuses its destination allocation, but SharedPlanarYCbCrImage::CopyData() still calls UpdateYCbCrTextureClient() for each newly decoded image. That routine maps the destination YCbCr storage and calls MappedYCbCrChannelData::CopyInto() for the Y, Cb and Cr channels.

Thus:
- backing allocation can be reused across frames;
- decoded Y/Cb/Cr bytes are still copied into the recycled backing storage each frame;
- the later WebGL YUV upload still uploads the three planes to reusable GL textures;
- these are distinct copy/upload stages, not evidence of duplicate full-frame RGB conversions.

### 14.4 Lifetime is intentionally tied to compositor release

The TextureClient recycler does not make a buffer reusable merely because the decoder has produced another frame. Reuse depends on the TextureClient's reference/notification lifecycle and WillRecycle state. The compositor may still be reading a frame; recycling it early would overwrite data still in use and corrupt rendering.

The pool cap of 5 is a bound on pooled idle clients, not the total number of live/in-flight video frame buffers. In-flight buffers can exceed the idle pool cap while compositor/VideoFrame references remain outstanding.

### 14.5 Optimization assessment

The source already contains two important optimizations:
- compatible YCbCr TextureClient backing allocations can be recycled (up to the configured idle pool limit);
- the WebGL GL helper reuses its three plane textures while dimensions remain stable.

The remaining confirmed work in this conditional path is the per-frame CPU copy from VideoToolbox's mapped planes into TextureClient storage, followed by the three per-frame GPU plane uploads.

No safe one-line patch is established:
- bypassing CopyData requires an ownership-transfer/adoption API; SharedPlanarYCbCrImage::AdoptData() currently asserts and returns NS_ERROR_NOT_IMPLEMENTED;
- returning a producer-owned CVPixelBuffer/IOSurface requires a complete iOS-compatible import and lifetime/synchronization path, not just skipping the copy;
- reusing a TextureClient before compositor release is unsafe;
- weakening the allocator compatibility predicate risks stale dimensions/strides/color metadata and memory corruption or incorrect colors.

### 14.6 Updated evidence status

- AppleVTDecoder → VideoData::CreateAndCopyData → ImageContainer image factory → SetVideoDataToImage(copy=true): **Audited**
- SharedPlanarYCbCrImage::CopyData → CreateEmptyBuffer → TextureClient recycler: **Audited**
- YCbCr backing allocation reuse: **Implemented upstream in pinned Gecko**
- Per-frame Y/Cb/Cr copy into TextureClient: **Confirmed by source**
- Recycle compatibility gates and five-idle-client pool limit: **Audited**
- Actual ImageContainer factory result and recycler hit rate in the user's target build: **Not runtime verified**
- Whether the user's WebGL live stream uses this native AppleVTDecoder route: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 15. ImageContainer factory branch: SharedPlanarYCbCrImage is conditional, not guaranteed

A further call-site audit qualifies the previous SharedPlanarYCbCrImage cost model.

ImageContainer::CreatePlanarYCbCrImage() first calls EnsureImageClient(), then selects:

1. SharedPlanarYCbCrImage(mImageClient) when an ImageClient exists and AsImageClientSingle() is true;
2. SharedPlanarYCbCrImage(mRecycleAllocator) when the container has a recycle allocator;
3. otherwise ImageFactory::CreatePlanarYCbCrImage(), which returns RecyclingPlanarYCbCrImage backed by BufferRecycleBin.

EnsureImageClient() returns immediately for a synchronous ImageContainer (mIsAsync == false). For asynchronous containers it attempts to obtain ImageBridgeChild and create an ImageClient; failure to obtain ImageBridge/ImageClient leaves the factory fallback possible.

### 15.1 Shared image branch

When the first or second branch is selected, AppleVTDecoder's VideoData::CreateAndCopyData() reaches SharedPlanarYCbCrImage::CopyData(). That image allocates/recycles a YCbCr TextureClient and copies source planes into its mapped storage. Its descriptor can then be SurfaceDescriptorBuffer and the WebGL GPU YUV upload path audited above may apply.

### 15.2 RecyclingPlanarYCbCrImage fallback branch

When neither shared branch is selected, ImageFactory returns RecyclingPlanarYCbCrImage. Its CopyData() obtains storage from BufferRecycleBin via AllocateBuffer(), then copies Y, Cb, Cr (and optional alpha) planes into that buffer with CopyPlane().

This fallback also reuses backing allocations where BufferRecycleBin can provide a compatible buffer, but it is not the SharedPlanarYCbCrImage/TextureClient recycler path. It must not be described as SurfaceDescriptorBuffer → GLBlitHelper YUV upload without tracing the subsequent image export path.

PlanarYCbCrImage::GetAsSourceSurface() creates a DataSourceSurface and calls ConvertYCbCrToRGB() when a CPU RGB surface is requested. The Image::BuildSurfaceDescriptorBuffer() generic export helper obtains GetAsSourceSurface(), maps it for reading, allocates an RGB SurfaceDescriptorBuffer and SwizzleData() copies it. Whether the live path invokes this export helper is a separate runtime/caller question; the source shows the potential CPU YUV→RGB + RGB copy boundary, not proof it occurs for the user's page.

### 15.3 Consequence: the current runtime image factory is a critical unknown

The earlier “one CPU plane copy + three GPU plane uploads” model is valid only when the actual ImageContainer returns SharedPlanarYCbCrImage and the WebGL upload sees its YCbCr SurfaceDescriptorBuffer.

If the actual container selects RecyclingPlanarYCbCrImage, the memory and export path is different and may include CPU YUV→RGB materialization. The pinned Gecko source alone does not identify which ImageContainer mode the user's Reynard GeckoView/media workload uses.

A safe next diagnostic must record the selected Image subclass and descriptor type once per decoder/image pipeline (or aggregate counts), not add per-frame logs. Until that is known, do not apply a patch to the shared image copy or YUV upload path.

## 16. Revised branch-aware status

- ImageContainer async/sync factory selection: **Audited**
- SharedPlanarYCbCrImage selection conditions: **Audited**
- RecyclingPlanarYCbCrImage fallback: **Audited**
- BufferRecycleBin reuse in fallback: **Audited**
- Potential CPU YUV→RGB export boundary in fallback: **Audited; caller/runtime use unconfirmed**
- Actual target ImageContainer mode and concrete image subclass: **Not runtime verified**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 17. Native HTMLMediaElement → AppleVTDecoder ImageContainer mode is asynchronous

The previously open question about the normal HTMLMediaElement video path can now be narrowed.

### 17.1 Exact construction chain

In pinned Gecko:

1. HTMLMediaElement::GetVideoFrameContainer() lazily creates a VideoFrameContainer.
2. It constructs the backing ImageContainer with:
   ImageUsageType::VideoFrameContainer, ImageContainer::ASYNCHRONOUS.
3. MediaDecoder::MediaDecoder() obtains that VideoFrameContainer from its MediaDecoderOwner.
4. MediaDecoder::GetImageContainer() returns the VideoFrameContainer's ImageContainer.
5. MediaFormatReader::DecoderFactory passes mOwner->GetImageContainer() to PlatformDecoderModule::CreateDecoder().
6. AppleDecoderModule::AsyncCreateDecoder() passes aParams.mImageContainer to AppleVTDecoder's constructor.
7. AppleVTDecoder::OutputFrame() uses this container in VideoData::CreateAndCopyData() on the UIKit software-image branch.

Therefore, for the ordinary HTMLMediaElement native AppleVTDecoder route, the ImageContainer is constructed in ASYNCHRONOUS mode by source design. This is not an assumption based on GeckoView or simulator configuration.

### 17.2 What ASYNCHRONOUS mode does and does not guarantee

ImageContainer's constructor calls EnsureImageClient() for ASYNCHRONOUS mode. EnsureImageClient() attempts to obtain ImageBridgeChild::GetSingleton() and create an ImageClient. If ImageBridgeChild is unavailable or CreateImageClient() fails, mImageClient remains null.

CreatePlanarYCbCrImage() then selects SharedPlanarYCbCrImage only if:
- mImageClient exists and AsImageClientSingle() is true; or
- a recycle allocator has been installed.

If neither condition holds, it falls back to ImageFactory::CreatePlanarYCbCrImage(), which returns RecyclingPlanarYCbCrImage.

Thus:
- HTMLMediaElement's native video ImageContainer is definitely ASYNCHRONOUS.
- The existence of a functioning ImageBridge/ImageClient is runtime/process configuration dependent.
- ASYNCHRONOUS alone does not prove that every frame is SharedPlanarYCbCrImage.
- The actual target iOS build must verify ImageBridge singleton and ImageClient creation.

### 17.3 Scope: this does not identify the user's canvas live-stream path

The user's observed player element was a WebGL2 canvas. That observation does not establish that the page uses HTMLMediaElement's native video pipeline; it may be drawing frames from HTMLMediaElement, WebCodecs, a worker/WASM decoder, or another transport.

This section resolves the container mode only for the native HTMLMediaElement/AppleVTDecoder path. It does not assign that path to the user's live page.

### 17.4 Next highest-value trace

Continue by tracing the iOS ImageBridgeChild initialization and ImageClient creation lifecycle in the GeckoView process, including:
- when ImageBridgeChild::GetSingleton() is initialized on UIKit;
- whether it is available before the first video frame;
- whether CreateImageClient(CompositableType::IMAGE) succeeds for the video container;
- whether mImageClient->AsImageClientSingle() is true on this target;
- how process/compositor restart and actor shutdown affect the container fallback.

Do not force ASYNCHRONOUS mode or bypass ImageBridge failure handling. The fallback is a correctness path.

## 18. Revised status

- HTMLMediaElement video ImageContainer mode: **Audited — ASYNCHRONOUS**
- MediaDecoder → MediaFormatReader → AppleDecoderModule → AppleVTDecoder container propagation: **Audited**
- ImageBridgeChild/ImageClient availability on the target iOS GeckoView runtime: **Not verified**
- SharedPlanarYCbCrImage selection in the target runtime: **Conditional; not verified**
- User's WebGL2 live page media source path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 19. ImageBridgeChild initialization and the ImageClient availability gate

The pinned source exposes the lifecycle that determines whether the asynchronous HTMLMediaElement ImageContainer can select SharedPlanarYCbCrImage.

### 19.1 ImageBridgeChild is created as part of compositor protocol setup

GPUProcessManager::CreateTopLevelCompositor() calls EnsureProtocolsReady() before creating the compositor session.

EnsureProtocolsReady() calls:
- EnsureCompositorManagerChild();
- EnsureImageBridgeChild();
- EnsureVRManager().

EnsureImageBridgeChild():
- returns immediately if ImageBridgeChild::GetSingleton() already exists;
- calls ImageBridgeChild::InitSameProcess() when no GPU child process is used;
- otherwise creates PImageBridge endpoints and calls ImageBridgeChild::InitWithGPUProcess().

Both ImageBridge initialization methods create the named ImageBridgeChld thread and publish the singleton only after dispatching the IPDL bind operation to that thread. The same-process path creates ImageBridgeParent in the same process; the GPU-process path binds the child endpoint to the GPU process.

This establishes that a compositor session created through GPUProcessManager's normal top-level path also establishes ImageBridgeChild before the session is returned.

### 19.2 What this means for native HTMLMediaElement video

Combining sections 17 and 19:

1. HTMLMediaElement lazily creates an ASYNCHRONOUS VideoFrameContainer ImageContainer.
2. A normal top-level compositor creation through GPUProcessManager first calls EnsureProtocolsReady().
3. That setup initializes ImageBridgeChild, either same-process or with the GPU process.
4. When the video ImageContainer is later created, EnsureImageClient() can obtain the singleton and call CreateImageClient().
5. CreateImageClient() synchronously dispatches creation to the ImageBridge thread; CreateImageClientNow() checks CanSend(), creates the ImageClient, and connects it to the ImageContainer.

For this normal lifecycle, ImageBridge availability is expected before the first HTML video frame. However, the source still has legitimate fallback cases: compositor setup not yet performed, ImageBridge teardown/restart, actor not sendable, or ImageClient creation failure.

### 19.3 Remaining distinction: ImageClientSingle vs shared TextureClient recycler

The existence of ImageClient does not by itself prove the factory chooses the first SharedPlanarYCbCrImage branch. The factory explicitly checks ImageClient::AsImageClientSingle(). If that returns false, it can still select the SharedPlanarYCbCrImage recycle-allocator branch only if a recycle allocator is installed; otherwise it falls back to RecyclingPlanarYCbCrImage.

The next source check is therefore the concrete ImageClient type returned for CompositableType::IMAGE and the semantics of AsImageClientSingle() on the iOS WebRender compositor. Do not infer this from the existence of ImageBridgeChild alone.

### 19.4 Scope and limitations

- This is a source-level lifecycle result for the normal top-level compositor path, not a runtime trace of the user's installed Reynard build.
- It does not prove that a specific page uses native HTMLMediaElement/AppleVTDecoder.
- It does not establish which ImageClient subclass is returned or whether AsImageClientSingle() is true.
- It does not establish GPU process enabled/disabled state for the user's exact build configuration.

## 20. Revised status

- HTMLMediaElement ImageContainer: **ASYNCHRONOUS — Audited**
- GPUProcessManager top-level compositor → EnsureProtocolsReady → ImageBridgeChild: **Audited**
- ImageBridge same-process and GPU-process initialization: **Audited**
- ImageClient creation path and CanSend gate: **Audited**
- Concrete ImageClient subclass / AsImageClientSingle() on iOS: **Open**
- Actual ImageContainer factory result in target runtime: **Not runtime verified**
- User's WebGL2 live page source path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 21. Concrete ImageClient type resolves the primary HTML video factory branch

The final factory-type check resolves the remaining static uncertainty for the normal HTMLMediaElement path.

### 21.1 CompositableType::IMAGE always constructs ImageClientSingle

In ImageClient::CreateImageClient(), the switch for CompositableType::IMAGE directly constructs:
ImageClientSingle(aForwarder, aFlags, CompositableType::IMAGE, aUsageType).

ImageClientSingle overrides AsImageClientSingle() and returns this. The base ImageClient implementation returns nullptr.

ImageBridgeChild::CreateImageClientNow() calls ImageClient::CreateImageClient(CompositableType::IMAGE, aImageContainer->mUsageType, this, TextureFlags::NO_FLAGS), then connects the client to the ImageContainer if non-null.

### 21.2 Consequence for HTMLMediaElement + normal compositor startup

Combine the confirmed call chain:

1. HTMLMediaElement creates ImageContainer::ASYNCHRONOUS.
2. Normal GPUProcessManager top-level compositor setup calls EnsureProtocolsReady(), which initializes ImageBridgeChild.
3. EnsureImageClient() obtains ImageBridgeChild and calls CreateImageClient(CompositableType::IMAGE).
4. That factory creates ImageClientSingle.
5. ImageClientSingle::AsImageClientSingle() returns this.
6. ImageContainer::CreatePlanarYCbCrImage() therefore selects SharedPlanarYCbCrImage(mImageClient), provided ImageClient creation succeeds.

This means the normal native HTMLMediaElement/AppleVTDecoder path does not merely have a theoretical SharedPlanarYCbCrImage branch: **when ImageBridge is initialized and the ImageClient is successfully connected, the factory deterministically selects SharedPlanarYCbCrImage.**

The fallback to RecyclingPlanarYCbCrImage is limited to cases where ImageClient is absent/creation fails and no recycle allocator exists. It is not the normal successful async IMAGE-client path.

### 21.3 Updated confidence and remaining runtime questions

Source-level confidence:
- ASYNCHRONOUS ImageContainer: **Confirmed**
- ImageBridge initialized by normal top-level compositor setup: **Confirmed**
- CompositableType::IMAGE factory type: **ImageClientSingle — Confirmed**
- AsImageClientSingle() result: **non-null — Confirmed**
- SharedPlanarYCbCrImage selected after successful ImageClient creation: **Confirmed by deterministic branch logic**

Still runtime dependent:
- Whether the installed Reynard target creates the normal top-level compositor before the first video frame;
- whether ImageBridge IPC is connected/CanSend at that moment;
- whether a compositor/GPU process crash or restart triggers fallback;
- whether the user's actual canvas stream uses this HTMLMediaElement/AppleVTDecoder pipeline at all.

### 21.4 Practical optimization implication

For a normal native HTMLMediaElement video on the pinned iOS GeckoView path, focus the next implementation audit on:
- SharedPlanarYCbCrImage's TextureClient allocation and recycling;
- per-frame UpdateYCbCrTextureClient plane copies;
- ImageClientSingle::UpdateImage() and TextureClient forwarding/recycling;
- the later WebRender YUV texture upload path.

Do not spend effort optimizing RecyclingPlanarYCbCrImage as the default path unless runtime evidence shows ImageBridge/ImageClient creation failure.

## 22. Revised status

- HTMLMediaElement async ImageContainer: **Audited**
- ImageBridge initialization via top-level compositor setup: **Audited**
- CompositableType::IMAGE -> ImageClientSingle: **Audited**
- AsImageClientSingle() returns non-null for this client: **Audited**
- Successful normal async HTML video path -> SharedPlanarYCbCrImage: **Source-confirmed**
- ImageBridge failure/restart fallback behavior: **Audited; runtime frequency unknown**
- User's WebGL2 live page source path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 23. ImageClientSingle forwarding does not add a second YCbCr plane copy

The final handoff from SharedPlanarYCbCrImage to ImageBridge is important because a superficial reading could mistake it for another frame copy.

### 23.1 SharedPlanarYCbCrImage owns an already-populated TextureClient

- SharedPlanarYCbCrImage::GetTextureClient() returns mTextureClient directly.
- SharedPlanarYCbCrImage::CopyData() allocates/recycles the TextureClient if needed, maps it for writing, calls UpdateYCbCrTextureClient(), and marks it immutable.
- The TextureClient's mapped Y/Cb/Cr storage is also referenced by the PlanarYCbCrData metadata held by the image.

### 23.2 ImageClientSingle::UpdateImage forwards the existing TextureClient

For each current image, ImageClientSingle::UpdateImage():
1. Calls image->GetTextureClient(GetForwarder()).
2. For SharedPlanarYCbCrImage, receives the already-populated mTextureClient.
3. Adds that TextureClient to the compositable.
4. Adds a TimedTextureClient record with timestamp, picture rect, frame ID and producer ID.
5. Calls TextureClient::SyncWithObject() using the forwarder's sync object.
6. Calls UseTextures() to forward the texture to the host.
7. Retains the TextureClient in mBuffers until it is no longer in the current image set.

The slow CreateTextureClientForImage() path is used only when image->GetTextureClient() returns null. Its YCbCr case creates a new YCbCr TextureClient and calls UpdateYCbCrTextureClient(), which is a copy. That is not the expected SharedPlanarYCbCrImage path because SharedPlanarYCbCrImage already returns its backing TextureClient.

### 23.3 Revised CPU copy accounting for the normal native HTML video path

When all the normal-path conditions hold (async ImageContainer, ImageBridge ImageClient creation succeeds, and native AppleVTDecoder UIKit software-image output):

- VideoToolbox CVPixelBuffer planes are CPU-mapped/read.
- SharedPlanarYCbCrImage::CopyData() copies Y/Cb/Cr into the TextureClient backing storage.
- ImageClientSingle forwards that same TextureClient; it does not perform a second YCbCr plane copy in UpdateImage().
- The later WebGL SurfaceDescriptorBuffer path, if the page uses it, performs three CPU-memory-to-GPU plane uploads and GPU shader color conversion.

So the confirmed pipeline does not contain two consecutive CPU copies merely because the frame passes through ImageClientSingle. The clear copy boundary is decoder planes → TextureClient; later GPU uploads are a separate transfer.

### 23.4 Correctness and fallback

ImageClientSingle checks allocator IPC state before forwarding a texture and skips textures whose allocator is no longer open, covering GPU-process restart races. TextureClient::SyncWithObject() establishes the synchronization relationship before UseTextures() forwards the image. Do not remove this synchronization or bypass IPC-open checks to reduce CPU overhead.

If an image lacks a TextureClient, the slow fallback may create one. This fallback should be counted separately in diagnostics rather than optimized away blindly.

## 24. Revised status

- SharedPlanarYCbCrImage::GetTextureClient() returns the existing backing TextureClient: **Audited**
- ImageClientSingle::UpdateImage() reuses/forwards it: **Audited**
- Additional YCbCr copy in the normal UpdateImage() handoff: **Not present**
- Slow CreateTextureClientForImage() YCbCr copy fallback: **Audited; not expected for SharedPlanarYCbCrImage**
- TextureClient synchronization and IPC-open checks: **Audited**
- User's actual WebGL2 live page path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 25. Native WebRender YCbCr host handoff: three plane views, no host-side RGB conversion

The native HTMLMediaElement compositor path after ImageClientSingle::UseTextures() was traced into BufferTextureHost and RenderBufferTextureHost.

### 25.1 BufferTextureHost preserves the planar YCbCr descriptor

For a YCbCr BufferDescriptor:
- BufferTextureHost sets its format to YUV420 (or YUV420P10 where supported in its descriptor setup);
- NumSubTextures() returns 3;
- PushResourceUpdates() requires three image keys;
- it creates separate Y, Cb and Cr ImageDescriptors using their respective dimensions and strides;
- PushDisplayItems() calls PushYCbCrPlanarImage() with the three image keys plus color depth, YUV color space and color range.

This keeps the compositor input planar. It does not first create an RGB surface.

### 25.2 RenderBufferTextureHost maps and exposes the original plane memory

RenderBufferTextureHost::Lock():
- obtains the existing buffer/shmem pointer;
- creates wrapping DataSourceSurface views over Y, Cb and Cr plane pointers;
- maps each plane for reading;
- returns the selected plane's mapped data pointer and byte size through RawDataToWrExternalImage().

GetBufferDataForRender() returns pointers/strides from those mapped views. It does not allocate a new full-frame RGB image or copy the plane bytes in this host-side step. Unlock() unmaps the views.

This is a CPU mapping/access boundary, but mapping a wrapping DataSourceSurface is not itself a pixel copy. The renderer consumes the three external plane buffers and performs its backend upload/composition work.

### 25.3 Avoid conflating native compositor upload with WebGL VideoFrame upload

There are two separate downstream routes:

A. Native HTMLMediaElement video:
- SharedPlanarYCbCrImage → ImageClientSingle → BufferTextureHost → RenderBufferTextureHost;
- three YCbCr plane image keys;
- planar YCbCr display item;
- renderer consumes three mapped external plane buffers.

B. WebCodecs VideoFrame uploaded into a page's WebGL texture:
- WebGL TexImage/SurfaceDescriptorBuffer fast path can route through GLBlitHelper::BlitPlanarYCbCr();
- GL helper maintains three reusable GL plane textures and performs three glTexSubImage2D uploads plus shader conversion into the destination WebGL texture.

These routes share planar source data concepts but are not the same upload operation. Do not add the WebGL helper's three glTexSubImage2D calls to the native compositor path's cost model unless runtime evidence shows the page is doing both.

### 25.4 iOS implications and remaining backend question

The native YCbCr BufferTextureHost/RenderBufferTextureHost path is generic and does not rely on the unavailable MacIOSurface import route. The source confirms that Gecko can preserve YCbCr planes through the host handoff.

The remaining platform-specific question is how the iOS WebRender render backend consumes RenderBufferTextureHost external planes (GL renderer vs SWGL fallback, texture upload implementation, and whether uploads are reused or repeated). This requires tracing the actual UIKit RenderCompositor/backend selection and the Rust WebRender external-image upload path. Do not infer GPU upload count or CPU cost from the host mapping alone.

## 26. Revised status

- Native HTMLMediaElement → SharedPlanarYCbCrImage: **Source-confirmed on successful async ImageClient path**
- ImageClientSingle → BufferTextureHost YCbCr descriptor: **Audited**
- BufferTextureHost creates three planar image keys and PushYCbCrPlanarImage: **Audited**
- RenderBufferTextureHost maps/exposes original Y/Cb/Cr plane memory: **Audited**
- Extra CPU RGB conversion in this host handoff: **Not present in the traced functions**
- Actual iOS RenderCompositor backend and external-plane upload cost: **Open**
- WebGL VideoFrame upload remains a separate path: **Confirmed**
- User's WebGL2 live page source path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 27. UIKit WebRender compositor selection and native YCbCr consumption

This section traces the two Apple/UIKit compositor branches and the external planar-buffer handling.

### 27.1 UIKit build includes the native Apple compositor implementation

gfx/webrender_bindings/moz.build compiles and exports RenderCompositorNative.cpp for MOZ_WIDGET_TOOLKIT in ("cocoa", "uikit"). The same conditional compiles MetalDeviceManager.mm and RenderMacIOSurfaceTextureHost.cpp. This establishes that the native Apple compositor implementation is part of the UIKit source build; it does not mean that the Mac-only IOSurface texture-host implementation is automatically an iOS import path.

RenderCompositor::Create() has two relevant Apple branches:
- When UseSoftwareWebRender() is true and XP_DARWIN is defined (non-headless), it selects RenderCompositorNativeSWGL::Create().
- In the hardware path under XP_DARWIN, it selects RenderCompositorNativeOGL::Create() (or the layer-native OGL variant when enabled and creation succeeds).

The concrete runtime choice still depends on the target build macros and compositor options. The pinned source does not prove which branch a particular Reynard installation selected; that must be checked in its build configuration/runtime about:support or profiler output.

### 27.2 Hardware Native OGL path

RenderCompositorNativeOGL::Create() first tries RenderThread::Get()->SingletonGL(); if unavailable, it calls GLContextProvider::CreateForCompositorWidget(..., hardware WebRender=true, forceAccelerated=true), then requires MakeCurrent() to succeed.

Thus this path is GL-context based, not a direct Metal-native YCbCr import path. On UIKit, the actual GLContext provider and backend must still be resolved from the app's effective graphics configuration.

The Native OGL compositor uses its GL context to render into NativeLayer framebuffers. Do not infer from the existence of MetalDeviceManager or RenderMacIOSurfaceTextureHost that YCbCr BufferTextureHost planes are imported as IOSurface/Metal textures.

### 27.3 SWGL path reuses per-plane texture objects, but refreshes their buffer binding

RenderTextureHostSWGL::UpdatePlanes():
- allocates SWGL texture objects only while mPlanes.size() is smaller than GetPlaneCount();
- keeps the resulting PlaneInfo entries in mPlanes;
- maps each plane through RenderBufferTextureHost::MapPlane();
- selects the internal format from source format and color depth (YUV420 8-bit uses R8; higher-depth variants use R16);
- calls wr_swgl_set_texture_buffer() with each plane's data pointer, stride and dimensions;
- sets linear min/mag filters only when texture objects are first initialized.

For a stable three-plane YUV420 frame stream, this source shows reuse of the three SWGL texture objects rather than generating new texture IDs for every frame. It still remaps the plane memory and calls set_texture_buffer for each plane on each UpdatePlanes() invocation.

The exact cost/semantics of wr_swgl_set_texture_buffer() must not be mislabeled as a full pixel copy without inspecting SWGL's implementation. The C++ call passes the mapped pointer; the source alone here does not quantify whether SWGL copies, references, or stages the bytes internally.

LockSWGL() calls UpdatePlanes() once for a locked set, then returns either raw plane data or a native texture handle according to BackendNativeTexturePolicy(SOFTWARE). UnlockSWGL() clears the lock and calls UnmapPlanes(). This is a separate software-renderer route from GL RenderBufferTextureHost::Lock().

### 27.4 Hardware GL external-image upload path

For the normal hardware renderer, RenderBufferTextureHost::Lock(channel, GLContext*) maps the existing Y/Cb/Cr buffer and returns RawDataToWrExternalImage() for the requested plane. WebRender's renderer/upload.rs handles ExternalImageSource::RawData by passing the data pointer to TextureUploader::upload() for the target texture-cache rect, then unlocks the external image.

The upload function uses the already-resolved texture-cache texture for the update. It also accumulates existing profile counters including:
- TOTAL_UPLOAD_TIME
- TEXTURE_UPLOADS
- TEXTURE_UPLOADS_MEM
- UPLOAD_TIME
- UPLOAD_CPU_COPY_TIME
- STAGING_TEXTURE_ALLOCATION_TIME
- GPU_COPY_COMMANDS_TIME

This confirms a CPU-visible external plane data → WebRender texture-cache upload step in the hardware GL path. It does not prove that a fresh destination GL texture is allocated every frame: texture-cache entries are addressed by existing CacheTextureId, and upload() updates the selected rectangle. Actual texture-cache eviction/reallocation frequency remains a runtime metric.

The three planar channels produce independent external image updates. Therefore, for a native YCbCr video frame that is represented as three plane keys and updated each frame, expect three plane updates; measure bytes and upload time rather than assuming the cost from call count alone.

### 27.5 Diagnostic/optimization decision

Do not add a custom per-frame logger. Prefer existing WebRender profile counters and Gecko Profiler sampling to measure:
- total upload time and bytes uploaded during a fixed live-video interval;
- upload count and CPU-copy time;
- staging texture allocation and GPU-copy command time;
- RenderCompositor backend and WebRender software/hardware state;
- dropped frames / frame pacing alongside thermal observations.

For SWGL, separately measure whether the active path returns raw data or native texture handles under BackendNativeTexturePolicy and quantify UpdatePlanes/set_texture_buffer cost. Do not compare SWGL and Native OGL using the same assumptions.

Potential optimization candidates remain conditional:
- If hardware GL upload dominates, investigate texture-cache update/reuse and upload batching for YUV planes; do not bypass the cache or change color conversion.
- If SWGL dominates, inspect set_texture_buffer implementation and mapping overhead before modifying it.
- If decoder→TextureClient copy dominates, that requires an iOS-compatible producer-buffer import/ownership path; it cannot be removed by changing this compositor layer alone.

## 28. Revised status

- UIKit builds include RenderCompositorNative sources: **Audited**
- Hardware Apple branch selects Native OGL under XP_DARWIN: **Audited; target runtime selection unverified**
- Software Apple branch selects Native SWGL under XP_DARWIN: **Audited; target runtime selection unverified**
- Native OGL uses a GLContext and NativeLayer framebuffer path: **Audited**
- SWGL plane texture objects are reused and rebound to mapped plane buffers: **Audited**
- Hardware GL external plane path reaches TextureUploader::upload(): **Audited**
- Existing WebRender upload profiling counters: **Audited**
- Per-frame texture-cache eviction/reallocation frequency: **Not runtime verified**
- wr_swgl_set_texture_buffer internal copy/staging semantics: **Open**
- User's actual WebGL2 live page media source path: **Unknown**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 29. SWGL SetTextureBuffer semantics: direct external plane pointer for native YUV formats

The previously open question about whether wr_swgl_set_texture_buffer() copies each YUV plane is resolved for the normal 8-bit YUV420 and 10/16-bit R16-compatible plane formats.

### 29.1 C++/Rust bridge

RenderTextureHostSWGL::UpdatePlanes() passes the mapped plane pointer, stride and dimensions to wr_swgl_set_texture_buffer(). The Rust binding forwards these arguments directly to swgl::Context::set_texture_buffer(), which calls the SWGL C++ SetTextureBuffer() implementation.

### 29.2 SWGL SetTextureBuffer stores the external pointer

In gfx/wr/swgl/src/gl.cc:
- SetTextureBuffer() calls set_tex_storage() with the supplied buffer pointer and stride.
- set_tex_storage() computes should_free = (buf == nullptr) || format_requires_conversion(external_format, internal_format).
- When the format does not require conversion, should_free is false and Texture::set_buffer(buf, stride) stores the producer's pointer as the texture backing buffer.
- Texture::allocate() does not allocate/reallocate an internal pixel buffer while should_free is false.
- No memcpy/convert_copy occurs in this direct external-buffer branch.

For the audited YUV420 formats:
- 8-bit planes use GL_R8;
- higher-depth planes use GL_R16;
- the supplied internal format is already the corresponding native SWGL texture format.

The exact format_requires_conversion() predicate must remain the authority; do not generalize this zero-copy statement to every possible YUV format or format conversion.

### 29.3 Result for the SWGL path

When the YUV plane format maps directly to R8/R16 and no conversion is required, SWGL does not copy the source plane into a second SWGL-owned pixel buffer. It retains the external mapped pointer for sampling. The external source must remain valid while SWGL may access it, which is why RenderTextureHostSWGL's lock/unlock and MapPlane/UnmapPlanes lifetime is essential.

This is a genuine no-extra-copy handoff inside SWGL, not GPU hardware decoding and not an IOSurface import. The software renderer may still spend substantial CPU time sampling/converting/compositing the frame; avoiding a copy does not make SWGL equivalent to hardware GL rendering.

If a format conversion is required, set_tex_storage() switches to an internally managed buffer and calls convert_copy(); that is a separate fallback cost.

### 29.4 Optimization implication

Do not add an additional YUV copy or staging buffer to the SWGL route. It already avoids that copy for native R8/R16 plane formats. The next useful work is to verify whether the user's target build ever selects SWGL; if it does, measure CPU compositing cost separately from decoder copy and WebRender upload metrics.

## 30. Revised status

- wr_swgl_set_texture_buffer C++/Rust bridge: **Audited**
- SWGL Texture::set_buffer external pointer semantics: **Audited**
- Direct R8/R16 YUV plane path avoids SWGL-owned pixel copy: **Source-confirmed**
- Format-conversion fallback may allocate/copy: **Audited**
- Plane pointer lifetime depends on lock/unlock: **Audited**
- Target iOS WebRender backend selection: **Not runtime verified**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**


## 11. Correction: WebRender contains an EAGL-capable MacIOSurface host, but the normal iOS descriptor factory does not expose it

A deeper follow-up found an important distinction that the earlier report missed:

- `gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp` is compiled for both `cocoa` and `uikit` by `gfx/webrender_bindings/moz.build`.
- Its non-`XP_MACOSX` branch includes `GLContextEAGL.h`, asserts an EAGL context, and calls `MacIOSurface::BindTexImage()`. Thus the implementation is not intrinsically macOS-only; it contains an EAGL consumer implementation.
- `MacIOSurfaceTextureHostOGL.cpp` also creates and registers a `RenderMacIOSurfaceTextureHost`, including per-plane textures and GPU-fence handling.
- However, the normal descriptor-to-TextureHost factory route is gated: `gfx/layers/opengl/TextureHostOGL.cpp` includes `MacIOSurfaceTextureHostOGL.h` and handles `SurfaceDescriptorMacIOSurface` only under `#ifdef XP_MACOSX`. The caller in `gfx/layers/composite/TextureHost.cpp` dispatches the descriptor to `CreateTextureHostOGL()`, but UIKit does not compile the matching factory case.
- Therefore, the existence and UIKit compilation of the EAGL-capable RenderMacIOSurfaceTextureHost class do not prove that a normal UIKit `SurfaceDescriptorMacIOSurface` can reach it. The standard TextureHost factory currently blocks that route.

The AppleVTDecoder producer side is also decisive:

- The pinned `AppleVTDecoder` constructor sets `mUseSoftwareImages(true)` under `MOZ_WIDGET_UIKIT`.
- Consequently, the UIKit decoder always enters the `CVPixelBufferLockBaseAddress` + `VideoData::CreateAndCopyData()` branch in `OutputFrame()`; the alternate branch that wraps `CVPixelBufferGetIOSurface()` in `MacIOSurfaceImage` is not selected on this target.
- The alternate branch therefore cannot be treated as the current iOS native VideoToolbox output path, even though MacIOSurface image and EAGL consumer classes exist in the source tree.

### Corrected engineering conclusion

Do not say that Gecko has no EAGL-capable WebRender IOSurface consumer code. It does. The accurate conclusion is narrower:

1. An EAGL-capable `RenderMacIOSurfaceTextureHost` implementation exists and is compiled for UIKit.
2. The ordinary `SurfaceDescriptorMacIOSurface` → `TextureHostOGL` factory route remains gated by `XP_MACOSX`, so that implementation is not shown to be reachable through the normal iOS descriptor path.
3. UIKit AppleVTDecoder currently forces `mUseSoftwareImages=true`, so it does not produce the MacIOSurfaceImage branch in the first place.
4. Enabling IOSurface output on iOS would require a verified producer-to-host route, not just removing the UIKit software-image setting. It must establish descriptor serialization, host construction, EAGL binding, GPU fence/synchronization, plane formats, and lifetime safety.

This correction supersedes any earlier blanket statement that an EAGL consumer implementation does not exist. It does not establish that a safe, end-to-end iOS IOSurface decode path is already available.

### Evidence status

- UIKit WebRender build includes RenderMacIOSurfaceTextureHost sources: **Source-verified**
- Non-macOS RenderMacIOSurfaceTextureHost uses EAGL and BindTexImage: **Source-verified**
- Standard SurfaceDescriptorMacIOSurface TextureHostOGL factory case is XP_MACOSX-only: **Source-verified**
- AppleVTDecoder UIKit forces software-image output: **Source-verified**
- End-to-end iOS AppleVTDecoder IOSurface delivery: **Not established; current producer branch does not select it**
- No source patch, no build, no device test, no measured thermal improvement.


## 12. Final reachability correction: the EAGL wrapper calls an unimplemented iOS BindTexImage

The previous section established that a WebRender wrapper class is compiled for UIKit and has a non-macOS EAGL branch. A final check of the actual callee changes the conclusion again:

- `gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp` calls `MacIOSurface::BindTexImage()` from `CreateTextureForPlane()`.
- `gfx/2d/MacIOSurface.cpp` implements the body of `MacIOSurface::BindTexImage()` only inside `#ifdef XP_MACOSX`.
- The non-`XP_MACOSX` branch ends in `MOZ_CRASH("unimplemented")`.
- Therefore, although the WebRender wrapper includes EAGL types and is compiled for UIKit, its attempt to bind a MacIOSurface plane through this function is not implemented for iOS and would hit the crash path if invoked.
- Separately, the normal `SurfaceDescriptorMacIOSurface` → `CreateTextureHostOGL()` case is also guarded by `XP_MACOSX`, so the normal UIKit descriptor route is not enabled either.

This is the definitive current source-level conclusion:

1. UIKit build contains a MacIOSurface WebRender wrapper with EAGL-shaped code.
2. The underlying `MacIOSurface::BindTexImage()` operation is explicitly unimplemented outside `XP_MACOSX`.
3. The ordinary descriptor factory does not create the MacIOSurface TextureHost on UIKit.
4. AppleVTDecoder itself forces `mUseSoftwareImages=true` on UIKit and therefore does not select its IOSurface output branch.

So there is **no demonstrated functional end-to-end AppleVTDecoder → MacIOSurfaceImage → EAGL/WebRender IOSurface import path in this pinned iOS build**. The earlier wording that the class provides an available EAGL consumer was too strong; it is a compiled wrapper/scaffold whose critical bind operation is unimplemented on iOS.

A real iOS implementation would need, at minimum, a UIKit implementation of IOSurface-to-EAGL texture binding (or a different supported import mechanism), a reachable TextureHost factory/descriptor path, and validation of synchronization, plane formats, color/HDR metadata, and lifetime. Do not simply remove `mUseSoftwareImages(true)`.

### Final evidence status

- WebRender wrapper class compiled for UIKit: **Source-verified**
- Wrapper contains EAGL branch: **Source-verified**
- `MacIOSurface::BindTexImage()` iOS branch: **Explicitly unimplemented / MOZ_CRASH**
- Standard MacIOSurface TextureHost factory on UIKit: **Not compiled**
- AppleVTDecoder UIKit producer selects IOSurface output: **No; software-image branch forced**
- End-to-end iOS IOSurface decode import: **Unavailable in the pinned source path**
- Source patch/build/device test/thermal A-B: **Not performed**

## 13. iOS alternative candidate: CoreVideo CVOpenGLESTextureCache, not MacIOSurface::BindTexImage

The iOS MacIOSurface::BindTexImage() path is unimplemented, but Apple exposes a separate CoreVideo API specifically for wrapping an existing CVImageBuffer as OpenGL ES textures:

- CVOpenGLESTextureCacheCreate() creates a cache associated with an EAGL context.
- CVOpenGLESTextureCacheCreateTextureFromImage() creates a CVOpenGLESTexture from an existing CVImageBuffer.
- The resulting texture name can be used by the corresponding GL ES context. Apple describes this as a texture-cache path for buffers such as 420v or BGRA without an application-managed full-frame copy.
- Apple documents that the source pixel buffer must be IOSurface-backed for this route; CVPixelBufferCreateWithBytes/PlanarBytes buffers are not eligible. See Apple QA1781.
- Apple's current documentation marks the OpenGL ES texture-cache API deprecated, so this is a legacy iOS 15/16 compatibility candidate, not a future-proof rendering architecture. Deprecation does not by itself mean it is unavailable on the project's iOS 15/16 targets.

### Existing Gecko source makes the candidate more concrete

The pinned AppleVTDecoder already has two output modes:

- UIKit currently forces mUseSoftwareImages(true), selecting planar YUV output and the CPU copy path.
- The alternate output configuration requests an IOSurface-backed bi-planar 4:2:0 pixel buffer and sets kCVPixelBufferOpenGLCompatibilityKey. Its output branch obtains CVPixelBufferGetIOSurface() and wraps the IOSurface in MacIOSurfaceImage.

This means the producer-side IOSurface output mode is not wholly hypothetical. However, it is not currently selected on UIKit, and its existing compatibility key is kCVPixelBufferOpenGLCompatibilityKey; Apple separately documents kCVPixelBufferOpenGLESCompatibilityKey. A UIKit implementation must verify the correct CoreVideo attributes and actual VideoToolbox output on iOS rather than assuming the macOS-oriented configuration is sufficient.

### Potential integration shape

A safer prototype should not try to make the iOS EAGL path call MacIOSurface::BindTexImage(). Instead, it should investigate a dedicated UIKit texture host / RenderTextureHost implementation that:

1. Retains the originating CVPixelBufferRef (or an owning wrapper) for the entire GPU-use lifetime.
2. Creates plane textures from the same CVPixelBuffer using a compositor-thread-owned CVOpenGLESTextureCache bound to the correct EAGL context.
3. Exposes the resulting GL texture handles through WebRender's external-image mechanism.
4. Preserves YUV matrix, range, transfer function, color primaries, visible rect, and per-plane dimensions.
5. Uses explicit synchronization and delays releasing CVPixelBuffer / CVOpenGLESTexture refs until WebRender has finished using the external image.
6. Handles context loss, cache flush, format/size changes, and decoder shutdown without use-after-free or cross-context GL calls.

A dedicated host is a significant integration project. Reusing the existing macOS MacIOSurface host by simply changing platform guards is unsafe: that host's critical bind call is explicitly unimplemented on iOS, and its descriptor factory is macOS-gated.

### Important unresolved constraints

- The existing AppleVTDecoder::CreateOutputConfiguration() uses kCVPixelBufferOpenGLCompatibilityKey; iOS may require kCVPixelBufferOpenGLESCompatibilityKey or both. This must be verified against real iOS VideoToolbox output.
- The actual pixel format returned by VideoToolbox must be queried and checked; do not assume all H.264/HEVC profiles return the same bi-planar format.
- The current EAGL/WebRender context ownership and RenderThread threading model must be respected. CVOpenGLESTextureCache and the EAGL context must not be used from arbitrary decoder callback threads.
- CoreVideo's texture wrapper avoids an explicit application-level CPU frame copy, but it does not prove zero GPU bandwidth, no driver-internal conversion, or lower device temperature.
- OpenGL ES texture-cache APIs are deprecated in current Apple documentation. For the strict iOS 15/16 target they remain a plausible compatibility path to test; a Metal path may be a separate future architecture, not a drop-in replacement for this Gecko EAGL renderer.

### Recommended next experiment (not yet implemented)

Before touching the decoder's default path, build a diagnostic-only iOS prototype behind an opt-in pref:

- At VideoToolbox output, record pixel format, plane count, IOSurface presence, dimensions, and compatibility attributes once per format change (not every frame).
- On the compositor GL thread, attempt CVOpenGLESTextureCache creation and texture creation for each plane, checking return codes and GL errors.
- Render a short controlled clip and compare color/range/orientation with the current YUV path.
- Track texture creation failures, frame drops, retained CVPixelBuffer count, GPU wait time, CPU time, memory, and thermal state.
- Keep the existing software YUV path as an immediate fallback.

Do not switch UIKit's default mUseSoftwareImages value yet. The candidate is source/API-supported but not yet proven in this Gecko embedder.

### Evidence status

- Apple CVOpenGLESTextureCache wraps existing CVImageBuffer into GL ES textures: Apple API documented
- IOSurface backing requirement: Apple QA documented
- Existing Gecko alternate VT output config requests IOSurface-backed bi-planar output: Source-verified
- Existing UIKit path selects that mode: No
- CVOpenGLESTextureCache integration with Gecko WebRender external images: Not implemented / not verified
- iOS 15/16 device compatibility and thermal benefit: Not tested
- No source patch or build in this section.

## 14. WebRender external-image ownership and EAGL thread integration

This section traces the pinned Gecko external-image registration and lifetime path needed by a future UIKit CoreVideo texture host. The findings below are source-audited at Gecko `33d569888c777e03a147c8318550602589eca55d`.

### 14.1 The integration contract is a pair of hosts, not just a GL texture

The existing architecture separates two responsibilities:

- A compositor-side `layers::TextureHost` owns/represents the incoming texture descriptor, supplies size/format/color metadata, emits WebRender resource updates, and controls registration lifetime.
- A render-thread-side `wr::RenderTextureHost` implements `Lock(channel, GLContext*)` / `Unlock()` and returns the external GL texture or raw plane data to WebRender.

`TextureHost::EnsureRenderTexture()` allocates/accepts an ExternalImageId and invokes the subclass's `CreateRenderTexture()`. The corresponding host registers the render-side object through `RenderThread::RegisterExternalImage()`. `TextureHost::Finalize()` calls `MaybeDestroyRenderTexture()`, which unregisters that ID. A UIKit solution therefore needs a producer/descriptor path plus both host halves; implementing only a `RenderTextureHost` is insufficient.

The ordinary `BufferTextureHost::CreateRenderTexture()` demonstrates the registration pattern, but its `RenderBufferTextureHost` wraps CPU/shared-memory planes. Android `SurfaceTextureHost::CreateRenderTexture()` demonstrates a platform-native producer host registering a platform-specific render host. These are architectural examples, not a ready iOS implementation.

### 14.2 RenderThread is the required GL ownership boundary

The pinned `RenderThread.h` explicitly documents that GL context(s) should be created and used on the Renderer thread only. `RenderThread::CreateSingletonGL()`, `SingletonGL()`, and device initialization assert `RenderThread::IsInRenderThread()`. `RenderTextureHost` destruction also release-asserts that it occurs on the RenderThread.

By contrast, `RegisterExternalImage()` and `UnregisterExternalImage()` are documented as callable from any thread and protect the external-image maps with `mRenderTextureMapLock`. Registration is therefore not permission to create/use EAGL objects on the calling thread.

**Design consequence:** create and use `CVOpenGLESTextureCacheRef`, `CVOpenGLESTextureRef`, and their GL texture names lazily from the render host's `Lock(..., aGL)` on the RenderThread, using the exact GL context passed by WebRender. The host must verify that context is an EAGL context and that the cache is bound to that context. Never create or bind these objects in the VideoToolbox output callback or on the decoder/RDD thread. Cache/context teardown and GL deletion must also occur on the owning render thread, including context-loss handling.

### 14.3 Registration and unregistration are asynchronous with respect to host destruction

`RegisterExternalImage()` inserts a ref-counted `RenderTextureHost` into `mRenderTextures` under a mutex. It release-asserts on an ExternalImageId collision. `UnregisterExternalImage()`, when called off the RenderThread, removes the map entry, retains the host in `mRenderTexturesDeferred`, and posts `DeferredRenderTextureHostDestroy()` to the Renderer thread. This ensures the host's destructor runs on the correct thread; it does not itself prove that the GPU has finished sampling the last submitted frame.

The WebRender wrapper pattern adds another layer: `GPUVideoTextureHost` registers a `RenderTextureHostWrapper` that resolves/holds the wrapped render host, while `TextureHost::Finalize()` and `GPUVideoTextureHost::MaybeDestroyRenderTexture()` unregister the IDs they own. `WebRenderTextureHost` explicitly does not unregister the wrapped render host because it does not own its registration. A UIKit design must document which object owns each ID and ensure exactly one unregister for every successful registration.

### 14.4 Frame retirement must be tied to WebRender's use of the image

The existing `AsyncImagePipelineManager::HoldExternalImage()` keeps `TextureHost` objects either until submission or until rendering completes, depending on `NeedsDeferredDeletion()`. The pipeline's render-completion bookkeeping later releases those held references. This is the relevant lifetime model for decoder frames: a `CVPixelBufferRef` and every `CVOpenGLESTextureRef` derived from it must remain retained while WebRender can still access the external image, not merely until the decoder callback returns or the next frame arrives.

A custom host must not interpret `Unlock()` as proof that the GPU has completed all queued sampling. `Unlock()` marks the end of WebRender's external-image lock interval; actual object/frame retirement must follow the existing TextureHost/AsyncImagePipelineManager hold and renderer completion protocol. If the chosen backend or frame route cannot establish that guarantee, retain the buffer conservatively or use the existing copied-YUV fallback. Do not recycle a CVPixelBuffer just because a new frame was decoded.

### 14.5 Plane and metadata contract

The existing MacIOSurface render host exposes per-plane GL handles and dimensions, reports plane count, and returns a combined YUV color-space value. A CoreVideo-backed UIKit host needs equivalent explicit behavior:

- For bi-planar 4:2:0, expose Y and interleaved CbCr as two planes, with their own dimensions and compatible GL formats; do not pretend it is the three-plane `BufferTextureHost` layout.
- Preserve pixel format, bit depth, full/limited range, matrix, primaries, transfer function/HDR metadata, visible rectangle, and orientation.
- Return a correct external-image channel for each WebRender image key and ensure the descriptors/resource updates use the same plane count and layout.
- Validate actual VideoToolbox output format and IOSurface backing at runtime; reject unsupported formats and fall back cleanly.

The current `BufferTextureHost::NumSubTextures() == 3` and its Y/Cb/Cr descriptors cannot simply be copied for a bi-planar CVPixelBuffer. Plane mapping and WebRender's YUV sampling/color conversion must agree exactly.

### 14.6 The GPUVideo wrapper is useful, but not the producer solution

`GPUVideoTextureHost` shows how a WebRender external image can wrap another TextureHost's render image using a second external ID and `RenderTextureHostWrapper`. This can be useful if the new iOS TextureHost is first created and registered through an existing TextureHost lifecycle. However, the existing `GPUVideoTextureClient` is specifically backed by `IGPUVideoSurfaceManager` and a `SurfaceDescriptorGPUVideo`; it does not automatically transport an arbitrary `CVPixelBufferRef` from UIKit VideoToolbox output.

The iOS AppleVTDecoder path currently produces copied planar images. To use a CVPixelBuffer-backed host, a complete producer-to-compositor handoff must be designed: retain/transfer an IOSurface-backed frame across the process boundary, serialize a valid descriptor/handle, create the UIKit TextureHost from it, and then register its RenderTextureHost. The existing MacIOSurface descriptor route remains unavailable on UIKit, and the current `GPUVideoTextureClient` is not a drop-in bridge.

### 14.7 Safe prototype boundary

The next implementation should remain opt-in and should not alter the default UIKit decoder path. Before implementation, the design must settle:

1. The exact cross-process frame descriptor and ownership transfer from VideoToolbox/RDD to the compositor side.
2. A UIKit-specific TextureHost creation route, including descriptor validation and fallback.
3. A RenderTextureHost that lazily imports each CVPixelBuffer plane through a RenderThread-owned EAGL/CVOpenGLESTextureCache.
4. Per-frame ref retention through the WebRender render-completion lifetime, including GPU work still in flight after `Unlock()`.
5. Exact bi-planar format/color/HDR metadata mapping and context-loss cleanup.
6. Failure behavior that returns to the existing copied YUV path without corrupting playback.

No source patch is justified yet. The current evidence establishes an architectural insertion point, not a working iOS implementation or a proven reduction in thermal load.

### Evidence status

- TextureHost / RenderTextureHost two-sided architecture: **Source-audited**
- Register/unregister ownership and ExternalImageId collision assertion: **Source-audited**
- RenderThread-only GL context and RenderTextureHost destruction: **Source-audited**
- Off-thread unregister deferred destruction: **Source-audited**
- AsyncImagePipelineManager frame/reference hold until render completion: **Source-audited**
- CoreVideo texture cache creation on the RenderThread: **Required design inference; not implemented**
- CVPixelBuffer retention through actual GPU completion: **Required; not implemented**
- UIKit-specific TextureHost/RenderTextureHost and cross-process descriptor: **Not implemented**
- Correct bi-planar YUV/HDR mapping: **Not implemented**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 15. Updated next steps

1. Audit the exact VideoToolbox output process and ImageContainer/TextureClient handoff on iOS to determine where an IOSurface-backed frame can be retained and serialized without copying.
2. Audit the existing `SurfaceDescriptorMacIOSurface`, IOSurface port/handle serialization, and remote decoder descriptor contracts; identify whether a UIKit-safe descriptor already exists or a new one is required.
3. Audit WebRender's external-image plane-key/resource-update protocol for two-plane bi-planar YUV and its color-space conversion.
4. Only after these are proven, write a detailed opt-in implementation plan. Do not change the default decoder path or start a full build.


## 16. Existing UIKit MacIOSurface producer/descriptor path: closer than previously established, but still blocked at import and frame-pool safety

A further pinned-source trace found that several pieces previously described as hypothetical already exist in the UIKit build. This narrows the work required, but does not make the path functional or safe yet.

### 16.1 AppleVTDecoder already has an IOSurface-backed NV12/P010 output mode

In `AppleVTDecoder::CreateOutputConfiguration()`, when `mUseSoftwareImages == false`, Gecko requests:

- bi-planar 4:2:0 output: NV12 for 8-bit, P010 for 10-bit;
- full-range or video-range pixel format according to the decoder's configured color range;
- IOSurface-backed buffers via `kCVPixelBufferIOSurfacePropertiesKey` and `kIOSurfaceIsGlobal`;
- `kCVPixelBufferOpenGLCompatibilityKey`.

The UIKit constructor currently sets `mUseSoftwareImages(true)`, so this mode is not selected by default. The output callback's alternate branch obtains `CVPixelBufferGetIOSurface()`, wraps it in `MacIOSurface`, and creates `MacIOSurfaceImage`.

### 16.2 MacIOSurface image, texture data, descriptor, and host code are compiled for UIKit

The pinned build files show:

- `MacIOSurfaceImage.cpp` and its public header are included for both `cocoa` and `uikit`.
- `MacIOSurfaceTextureClientOGL.cpp` and `MacIOSurfaceTextureHostOGL.cpp` are also included for both `cocoa` and `uikit`.
- `MacIOSurfaceImage::GetTextureClient()` creates `MacIOSurfaceTextureData`.
- `MacIOSurfaceTextureData::Serialize()` serializes `SurfaceDescriptorMacIOSurface` using `mSurface->GetIOSurfaceID()`, opacity, YUV color space, transfer function, and optional fence holder ID.
- `MacIOSurfaceTextureHostOGL` looks up the IOSurface using `MacIOSurface::LookupSurface()`.
- `MacIOSurface::LookupSurface()` calls `IOSurfaceLookup()` without an `XP_MACOSX` guard.
- `MacIOSurfaceTextureHostOGL::NumSubTextures()` already recognizes NV12 as two planes and P010 as two planes. Its `PushResourceUpdates()` emits the corresponding R8/RG8 or R16/RG16 plane descriptors and image keys.

This is significant: UIKit already compiles a producer-side IOSurface image/TextureClient serializer and a compositor-side IOSurface TextureHost implementation with bi-planar YUV resource updates. The earlier description that the iOS producer/descriptor side was wholly absent was too broad.

### 16.3 The current factory and render importer remain the two direct blockers

Despite those compiled classes:

- `TextureHostOGL.cpp` handles `SurfaceDescriptorMacIOSurface` only inside `#ifdef XP_MACOSX`; the UIKit factory does not instantiate `MacIOSurfaceTextureHostOGL`.
- If that factory guard were merely broadened, `MacIOSurfaceTextureHostOGL::CreateRenderTexture()` currently creates `RenderMacIOSurfaceTextureHost`.
- `RenderMacIOSurfaceTextureHost::Lock()` calls `MacIOSurface::BindTexImage()`.
- The non-`XP_MACOSX` implementation of `MacIOSurface::BindTexImage()` ends in `MOZ_CRASH("unimplemented")`.

Therefore, two concrete changes would still be needed before this existing path can render on UIKit: a UIKit descriptor-factory route and a UIKit-capable RenderTextureHost importer (for example, a CoreVideo EAGL texture-cache importer). Enabling only the factory case would expose a crash path, not enable video.

### 16.4 Critical cross-process lifetime warning: the current descriptor transports an IOSurface ID

The existing descriptor serializes `IOSurfaceGetID()`, and the receiver resolves it with `IOSurfaceLookup()`. Apple's current `CVPixelBufferCreateWithIOSurface` documentation explicitly warns that when CVPixelBuffers from a CVPixelBufferPool are shared across processes, the pool must not reuse a buffer while its IOSurface is still in use elsewhere. Apple states that CoreVideo/IOSurface handle this automatically when sharing with `IOSurfaceCreateMachPort` / `IOSurfaceLookupFromMachPort`, but **not** when passing IOSurface IDs.

This matters directly to the proposed decoder path: VideoToolbox commonly manages output buffers through a pool, and the compositor may still be sampling a frame after the decoder has advanced. Retaining an IOSurface lookup wrapper in the receiving process is not, by itself, proof that the originating VideoToolbox pool will not recycle the same pixel buffer for a later frame.

The current Gecko descriptor's ID-based transport therefore needs a specific pool-reuse/lifetime solution before it can be reused for asynchronous VideoToolbox frames. Candidate approaches to investigate include a Mach-port-based IOSurface handoff or an explicit cross-process release/acknowledgement protocol that keeps the originating CVPixelBuffer alive until compositor/GPU use is complete. Do not assume `IOSurfaceIncrementUseCount()` alone solves the CVPixelBufferPool contract without Apple documentation and a device test.

### 16.5 Revised implementation map

The narrowest plausible route is now:

1. Keep the existing `MacIOSurfaceImage` → `MacIOSurfaceTextureData` → `SurfaceDescriptorMacIOSurface` producer path, subject to verifying that the actual iOS decoder and TextureForwarder topology uses it.
2. Add a UIKit-specific factory branch for the existing descriptor, but route it to a new UIKit RenderTextureHost rather than the existing `RenderMacIOSurfaceTextureHost`.
3. In that host, reconstruct/retain a CoreVideo image buffer from the IOSurface on the RenderThread, then create EAGL plane textures with `CVOpenGLESTextureCache`.
4. Solve cross-process IOSurface transfer and VideoToolbox pool reuse before considering this production-safe.
5. Keep a runtime fallback to the current copied three-plane YUV path for unsupported formats, missing IOSurface backing, import failures, or lifetime uncertainty.

The existing `MacIOSurfaceTextureHostOGL::PushResourceUpdates()` provides a useful reference for NV12/P010 plane descriptors. Its current `CreateRenderTexture()` importer must not be reused unchanged on UIKit.

### Evidence status

- UIKit AppleVTDecoder alternate NV12/P010 IOSurface output config: **Source-audited; not selected by current UIKit default**
- UIKit MacIOSurfaceImage/TextureData source inclusion: **Source-audited**
- IOSurface ID descriptor serialization and lookup: **Source-audited**
- UIKit MacIOSurfaceTextureHostOGL source inclusion and NV12/P010 plane descriptors: **Source-audited**
- UIKit descriptor factory case: **Absent; XP_MACOSX-only**
- Existing RenderMacIOSurfaceTextureHost EAGL bind path: **Unusable on UIKit; callee crashes as unimplemented**
- Cross-process IOSurface ID / CVPixelBufferPool reuse safety: **Critical unresolved issue; Apple documentation warns IDs alone do not provide the same cross-process pool safety as Mach-port sharing**
- Actual iOS decoder process and forwarding topology for this path: **Not yet verified**
- UIKit CVOpenGLESTextureCache importer: **Not implemented**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 17. Next audit

1. Trace the actual iOS `AppleVTDecoder` process and the `ImageContainer` / `TextureForwarder` route used for its output.
2. Inspect the existing IOSurface Mach-port helpers and determine whether they can replace the ID-only handoff without changing other macOS users.
3. Verify whether `CVPixelBufferCreateWithIOSurface()` plus the returned pixel buffer can be safely used by `CVOpenGLESTextureCache` on iOS 15/16, including the required plane formats and attributes.
4. Only then decide whether to extend the existing MacIOSurface path or add a separate UIKit descriptor. No patch or build yet.


## 18. Existing IOSurface Mach-port transport and decoder-process selection

The cross-process lifetime issue from section 16 has a concrete existing Gecko building block: `layers::IOSurfacePort`.

### 18.1 IOSurfacePort already implements the safer Mach-port ownership model

Pinned `gfx/layers/ipc/IOSurfacePort.h/.cpp` defines:

- `IOSurfacePort::FromSurface()`, which creates an `IOSurfaceCreateMachPort()` send right and stores it in `UniqueMachSendRight`.
- `IOSurfacePort::GetSurface()`, which calls `IOSurfaceLookupFromMachPort()` and wraps the returned IOSurface reference.
- An explicit class contract: while the Mach port is alive, the IOSurface is automatically marked "in use", including while the port is in IPC transit.
- IPC `ParamTraits` that serialize/deserialize the Mach send right.

This is materially different from the existing `SurfaceDescriptorMacIOSurface`, which serializes a numeric `surfaceId` and the receiver calls `IOSurfaceLookup(surfaceId)`. It matches Apple's documented cross-process pool-safety distinction: the Mach-port route carries a lifetime-bearing right, whereas an IOSurface ID alone does not provide the same automatic pool-reuse protection.

The helper is already used by the remote macOS native-layer command path (`NativeLayerRemoteMac::FlushDirtyLayerInfoToCommandQueue()`), where a surface is sent in a `CommandChangedSurface`. This proves Gecko has an established Mach-port transport abstraction, but it does not prove it is already wired into `SurfaceDescriptorMacIOSurface` or the UIKit video pipeline.

### 18.2 A possible safer descriptor extension

A candidate design is to add a Mach-port-backed IOSurface transport to the video descriptor path, or introduce a UIKit-specific descriptor carrying `IOSurfacePort`, rather than relying only on `surfaceId`. The receiving TextureHost would resolve the surface from the port and keep the port alive for the entire frame-use lifetime.

Before reusing this helper, verify:
- whether the current IPDL `LayersSurfaces.ipdlh` can carry the move-only `IOSurfacePort` type (the existing helper's shown `ParamTraits` is Chrome IPC serialization, not proof of IPDL support);
- whether the port is transferred to the same process that owns the compositor's TextureHost;
- whether the port remains alive through WebRender's render-completion hold, not merely through descriptor construction;
- whether the source CVPixelBufferPool's reuse behavior is correctly constrained by the port's in-use lifetime on iOS 15/16;
- how failure, process crash, decoder flush, and frame eviction release the send right.

Do not change the existing shared macOS descriptor globally without compatibility analysis. A separate descriptor or an explicitly versioned field may be safer for a targeted UIKit implementation.

### 18.3 Decoder process is configuration-dependent on UIKit

Pinned `PDMFactory.cpp` and `StaticPrefList.yaml` show that:
- `media.rdd-process.enabled` defaults to false on the UIKit target because the default is true only for the listed desktop/Android platforms.
- `media.utility-process.enabled` also defaults to false on UIKit.
- `PDMFactory::CreateContentPDMs()` may create remote decoder modules when those process prefs are enabled.
- It starts the in-process `AppleDecoderModule` in the content PDM list only under the `media.allow-audio-non-utility` gate.
- The RDD process separately starts `AppleDecoderModule` when `media.rdd-applemedia.enabled` is true, but that does not override the default-disabled RDD process itself.

Thus the source does not justify an unconditional claim that iOS AppleVTDecoder always runs in the RDD process. For this iOS embedder, the actual process is determined by the app's effective prefs and decoder factory configuration. The next implementation audit must read the built app's effective prefs or trace process IDs at runtime before deciding whether the IOSurface descriptor crosses Content→GPU, Content→RDD, or stays in one process.

### Evidence status

- IOSurfacePort Mach-port create/lookup implementation: **Source-audited**
- IOSurfacePort lifetime contract while port exists/in transit: **Explicitly documented in Gecko source**
- Existing use in NativeLayerRemoteMac command transport: **Source-audited**
- SurfaceDescriptorMacIOSurface uses Mach port: **No; still numeric IOSurface ID**
- IOSurfacePort currently wired into UIKit VideoToolbox frame transport: **Not established**
- IPDL compatibility for IOSurfacePort: **Not established**
- iOS decoder process: **Configuration-dependent; effective Reynard prefs/runtime process not yet inspected**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 19. Next audit

1. Trace how the Reynard build sets `media.rdd-process.enabled`, `media.utility-process.enabled`, and `media.allow-audio-non-utility`; establish the actual decoder process.
2. Inspect the IPDL/Chrome IPC serialization constraints for `IOSurfacePort` and whether a move-only send right can be added to a new descriptor.
3. Determine whether the IOSurface Mach-port lifetime also prevents VideoToolbox's source pool from reusing the underlying CVPixelBuffer on the supported iOS versions; do not infer this from the class comment alone.
4. If those conditions hold, update the proposed UIKit descriptor/TextureHost design. No patch or build yet.


## 20. IPDL MoveOnly precedent and the default iOS decoder process

This audit resolves two important unknowns from section 18.

### 20.1 Gecko already transports IOSurfacePort as a MoveOnly IPDL field

The pinned `gfx/layers/ipc/PNativeLayerRemote.ipdl` contains the exact declaration pattern:

```ipdl
[MoveOnly] using mozilla::layers::IOSurfacePort from "mozilla/layers/IOSurfacePort.h";
```

It then embeds that type directly in an IPDL struct:

```ipdl
struct SurfaceTransferMacOS {
  IOSurfacePort Surface;
};
```

The protocol sends this struct in an asynchronous command array. This proves that Gecko's IPDL generator and IPC layer already support a move-only `IOSurfacePort` member in a transmitted struct. The existing helper is not limited to Chrome IPC `ParamTraits`; the same type is already used through generated IPDL serialization.

**Design consequence:** a separate UIKit IOSurface descriptor carrying `IOSurfacePort` is technically plausible without inventing a new Mach-port wrapper. A targeted descriptor can follow the same `[MoveOnly] using` pattern in `LayersSurfaces.ipdlh`. Whether it can safely be added to the existing `[Comparable] SurfaceDescriptor` union without changing its comparability contract still needs an IPDL-generation check. A new descriptor variant should not silently change existing macOS serialization.

The source also confirms `IOSurfacePort.cpp` is part of the common layers source list and the MacIOSurface texture client/host source files are compiled for both `cocoa` and `uikit`.

### 20.2 Default Gecko iOS configuration selects AppleMedia in the Content process

The pinned `StaticPrefList.yaml` gives the following defaults for UIKit/iOS:

| Preference | iOS default | Consequence |
|---|---:|---|
| `media.gpu-process-decoder` | false | No default GPU-process remote decoder module |
| `media.rdd-process.enabled` | false | No default RDD remote decoder module |
| `media.utility-process.enabled` | false | No default Utility remote decoder module |
| `media.allow-audio-non-utility` | `@IS_IOS@` = true | Enables in-process non-Utility PDM initialization |

In `PDMFactory::CreateContentPDMs()`, the remote GPU/RDD/Utility decoder modules are only added when their corresponding prefs are true. The `media.allow-audio-non-utility` gate then allows `AppleDecoderModule::Create()` to be started in the current Content process.

Therefore, for the pinned Gecko defaults, the expected Apple VideoToolbox decoder route on iOS is **in the Content process**, not RDD or Utility. This corrects the earlier uncertainty: a Content→GPU descriptor hop is not the default AppleVTDecoder path. It may still be changed by app prefs or a future build configuration, and the actual installed Reynard runtime prefs have not yet been inspected.

The current optimized workflow clones Reynard 0.24.3, applies the overlay, updates the pinned Gecko source, applies Gecko patches, and builds the iOS app. The workflow itself contains no explicit media-process preference override. A targeted search of the overlay branch found no direct assignments for the four process prefs, but this is not a substitute for reading the final packaged app's effective prefs at runtime.

### 20.3 Revised transport topology

Under the default pinned iOS configuration, the most likely direct frame route is:

`AppleVTDecoder (Content process)`
→ `VideoData / MacIOSurfaceImage`
→ `MacIOSurfaceTextureData::Serialize()`
→ `SurfaceDescriptorMacIOSurface`
→ `TextureHost` in the receiving compositor process.

The exact receiving process depends on the iOS compositor architecture and must still be traced. The important correction is that the producer is not presumed to be in RDD. The frame descriptor still uses a numeric IOSurface ID today, so the cross-process CVPixelBufferPool reuse issue remains if this route crosses a process boundary.

A UIKit-specific descriptor using `IOSurfacePort` now has a known IPDL precedent. It still needs:
- a descriptor/union representation compatible with IPDL comparability and move-only semantics;
- producer-side serialization that creates the port while the originating CVPixelBuffer remains retained;
- receiver-side IOSurface lookup and port retention until WebRender frame retirement;
- proof that this prevents VideoToolbox pool reuse for the complete GPU sampling lifetime on iOS 15/16;
- a clean fallback to copied YUV when any step fails.

### Evidence status

- MoveOnly IOSurfacePort in a transmitted IPDL struct: **Source-audited precedent**
- IOSurfacePort common source inclusion: **Source-audited**
- MacIOSurface texture client/host compilation for UIKit: **Source-audited**
- Default iOS GPU/RDD/Utility decoder prefs: **Source-audited**
- Default iOS in-process AppleDecoderModule gate: **Source-audited**
- Expected default AppleVTDecoder process: **Content process under pinned Gecko defaults; runtime override not ruled out**
- Reynard packaged effective prefs: **Not inspected**
- Exact receiving compositor process: **Not yet traced**
- New move-only SurfaceDescriptor variant and IPDL comparability: **Not implemented / generator validation pending**
- Mach-port lifetime protecting the actual VideoToolbox pool on iOS 15/16: **Not device-verified**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 21. Next audit

1. Trace the iOS CompositorBridge / ImageBridge / TextureForwarder route and identify the exact receiver process for `MacIOSurfaceTextureData`.
2. Trace how the current UIKit `MacIOSurfaceImage` gets a `TextureClient` and whether its IOSurface reference remains alive until TextureHost/renderer completion.
3. Inspect IPDL comparability rules and prototype only a compile-independent schema sketch for a MoveOnly IOSurfacePort descriptor; do not change source yet.
4. Inspect the iOS app's generated/default preference packaging to confirm no runtime override changes the decoder process.
5. Keep the current copied-YUV decoder path as the default until the full lifetime and fallback design is established.


## 22. UIKit descriptor reception has two additional explicit rejection points

A focused receiver-side trace confirms that the existing SurfaceDescriptorMacIOSurface route is not merely missing the WebRender importer. The descriptor is rejected before a usable host can be created on UIKit.

### 22.1 ImageBridgeParent explicitly whitelists MacIOSurface only on macOS

In ImageBridgeParent::AllocPTextureParent(), the accepted descriptor switch includes SurfaceDescriptorMacIOSurface only under the XP_MACOSX preprocessor branch. The UIKit target therefore reaches the default unsupported-descriptor branch and returns null (with an unreachable assertion) if this descriptor is sent through ImageBridge.

### 22.2 The generic TextureHost path reaches an OGL factory that is also macOS-only

TextureHost::Create routes TSurfaceDescriptorMacIOSurface to CreateTextureHostOGL(). Inside that factory, construction of MacIOSurfaceTextureHostOGL is guarded by #ifdef XP_MACOSX, not MOZ_WIDGET_TOOLKIT == "uikit".

On UIKit, the descriptor falls through to the factory's unsupported-descriptor default and produces no TextureHost. Thus even a direct CompositorBridge TextureHost allocation cannot currently make this descriptor render on iOS.

### 22.3 The iOS integration surface is larger than the two original blockers

The current path has these independent gates:

1. AppleVTDecoder UIKit constructor selects copied software images by default.
2. The alternate output can produce a MacIOSurfaceImage, but only when the software-image mode is disabled.
3. MacIOSurfaceTextureData::Serialize() emits the existing numeric-ID descriptor.
4. ImageBridgeParent rejects this descriptor on UIKit.
5. The generic TextureHost factory does not instantiate MacIOSurfaceTextureHostOGL on UIKit.
6. If the factory were broadened alone, its current RenderTextureHost importer reaches MacIOSurface::BindTexImage(), which is unimplemented on UIKit and crashes.
7. A new importer still needs the correct RenderThread EAGL context and the IOSurface Mach-port lifetime contract established in previous sections.

A correct patch therefore needs a UIKit-specific descriptor receive case in ImageBridgeParent where applicable, a UIKit TextureHost factory route, and a distinct UIKit RenderTextureHost importer. These should be wired together as one opt-in feature with strict format validation and a copied-YUV fallback. Do not broaden the existing macOS cases without a platform-specific importer.

### 22.4 What is known and what remains unknown about the receiving process

ImageBridgeParent has both a same-process creation path and a GPU-process creation path. The current source therefore supports more than one receiver topology. The actual Reynard runtime path still depends on compositor/GPU process startup and the KnowsCompositor / TextureForwarder instance supplied to the image. The current audit does not claim that every iOS frame necessarily crosses a process boundary; it establishes that any route which sends the existing MacIOSurface descriptor to ImageBridge is rejected on UIKit, and that the generic OGL TextureHost factory also lacks the UIKit case.

The next audit should inspect Reynard's actual iOS compositor startup and the KnowsCompositor forwarding path before choosing where the Mach-port descriptor is consumed.

### Evidence status

- ImageBridgeParent MacIOSurface descriptor case: **Explicitly XP_MACOSX-only**
- TextureHostOGL MacIOSurface factory case: **Explicitly XP_MACOSX-only**
- Generic TextureHost dispatch to OGL factory: **Source-audited**
- Current UIKit descriptor receiver path: **Rejected / no usable host**
- Actual Reynard receiver process and forwarder selection: **Not yet runtime-verified**
- Required patch surface: **ImageBridgeParent (if ImageBridge route), TextureHostOGL factory, new UIKit RenderTextureHost, and descriptor/producer serialization**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## 23. Next audit

1. Trace the app's iOS compositor startup and determine whether the video ImageContainer uses same-process ImageBridge, GPU-process ImageBridge, or CompositorBridge.
2. Trace KnowsCompositor::GetTextureForwarder() for the AppleVTDecoder-produced MacIOSurfaceImage to identify the exact allocator and receiver.
3. Inspect TextureHost actor lifetime and the existing TextureClient hold/release notifications to connect IOSurfacePort release to renderer frame retirement.
4. Only after receiver topology and ownership are proven, design the unified UIKit descriptor/host patch set. Keep it opt-in and do not build yet.


## 24. Critical correction: Reynard 0.24.3 overlay already implements the UIKit IOSurface route

The earlier sections 11–16 and 22 described the **unpatched upstream Gecko baseline**. They did not account for the platform patches shipped in Reynard 0.24.3. That distinction changes the conclusion substantially. The build workflow clones the 0.24.3 tag and calls its apply-patches.sh; that script applies every patch under patches/ recursively to the pinned Gecko submodule. The relevant patch index blobs match the audited Gecko source files.

The previous statements that UIKit always uses software images, that the MacIOSurface descriptor is rejected on iOS, and that BindTexImage necessarily crashes on UIKit are therefore **not true of the effective Reynard source after its overlay patches apply**. They remain true of the raw upstream Gecko files before those patches.

### 24.1 The overlay enables the direct IOSurface path on physical iOS devices

The Reynard AppleVTDecoder.cpp patch changes the UIKit constructor:

- Simulator: keep mUseSoftwareImages=true.
- Physical device: set mUseSoftwareImages=false when aKnowsCompositor exists and its WebRender compositor type is not SOFTWARE.
- Missing compositor or SOFTWARE compositor: retain the copied-image fallback.

The same patch changes the VideoToolbox output compatibility key to kCVPixelBufferOpenGLESCompatibilityKey on UIKit. The upstream alternate output branch already requests IOSurface-backed NV12/P010 buffers, wraps CVPixelBufferGetIOSurface(aImage) in MacIOSurface, and creates MacIOSurfaceImage.

Reynard also patches RenderCompositorNative::CompositorType() so the iOS native WebRender compositor reports CORE_ANIMATION when UseWebRenderCompositor is enabled. That is not SOFTWARE, so the AppleVTDecoder condition permits the IOSurface route for that compositor.

This is an image-transport choice, not proof that VideoToolbox selected a hardware decoder. Hardware acceleration status remains a separate question.

### 24.2 The overlay supplies the previously missing descriptor and receiver cases

The 0.24.3 overlay contains these exact platform changes:

- LayersSurfaces.ipdlh adds IOSurfacePort to SurfaceDescriptorMacIOSurface.
- IOSurfacePort.h/.cpp patches add retained copy semantics and const-reference IPC serialization.
- MacIOSurfaceTextureClientOGL.cpp creates IOSurfacePort::FromSurface() when serializing the descriptor, while retaining surfaceId as a fallback.
- MacIOSurfaceTextureHostOGL.cpp first resolves the surface through surfacePort.GetSurface(), then falls back to numeric IOSurface ID only if the port lookup fails.
- ImageBridgeParent.cpp broadens the accepted MacIOSurface descriptor case from XP_MACOSX to XP_MACOSX || XP_IOS.
- TextureHostOGL.cpp includes MacIOSurfaceTextureHostOGL and constructs it for XP_IOS as well as XP_MACOSX.

This means the previous section 22 finding that ImageBridgeParent and TextureHostOGL reject UIKit descriptors is superseded for the Reynard patched tree. The generic upstream Gecko baseline still has those guards, but the overlay changes both.

### 24.3 The overlay implements EAGL IOSurface import; CVOpenGLESTextureCache is not the active design

Reynard's MacIOSurface.cpp patch adds an XP_IOS BindTexImage path. For non-EGL GL contexts it selects the IOSurface pixel format and plane format, then calls a new MacIOSurfaceBindTexImageIOSurface() helper. The added MacIOSurfaceIOS.mm uses GLContextEAGL and calls EAGLContext's texImageIOSurface:target:internalFormat:width:height:format:type:plane: method.

The RenderMacIOSurfaceTextureHost.cpp patch changes the iOS texture target to GL_TEXTURE_2D and checks every CreateTextureForPlane() result. On import failure it deletes the partially created texture handles and returns InvalidToWrExternalImage instead of silently proceeding.

The 0.24.3 gfx/2d/moz.build patch includes MacIOSurfaceIOS.mm for the UIKit target. Therefore, the previously proposed CVOpenGLESTextureCache importer is an alternative research path, not a missing prerequisite for the current Reynard implementation. The current implementation uses the EAGL IOSurface import method.

Apple's EAGLContext documentation lists texImageIOSurface among its instance methods. Apple also marks EAGL/OpenGL ES deprecated, but that alone does not establish that the API is unavailable on iOS 15/16. The exact import formats and behavior still require physical-device validation.

### 24.4 Revised effective data path

For a physical iOS device with a non-SOFTWARE WebRender compositor, the patched source intends this path:

`VideoToolbox CVPixelBuffer`
→ `CVPixelBufferGetIOSurface()`
→ `MacIOSurface`
→ `MacIOSurfaceImage`
→ `MacIOSurfaceTextureData::Serialize()` + `IOSurfacePort`
→ `SurfaceDescriptorMacIOSurface`
→ UIKit `MacIOSurfaceTextureHostOGL`
→ `RenderMacIOSurfaceTextureHost`
→ RenderThread GL context
→ EAGL `texImageIOSurface` for each IOSurface plane
→ WebRender external texture sampling.

The current software-copy path remains the fallback for simulator, absent compositor, SOFTWARE compositor, and import/configuration cases that do not select the direct route.

### 24.5 Remaining correctness and performance questions in the existing implementation

The overlay provides an end-to-end source route, but the following points still need deeper audit and device validation:

1. **Mach-port failure fallback:** MacIOSurfaceTextureHostOGL falls back to IOSurfaceLookup(surfaceId) if surfacePort.GetSurface() fails. For a new iOS VideoToolbox frame, this can silently fall back to the ID-only sharing mode that Apple warns does not provide the same CVPixelBufferPool cross-process reuse protection. The iOS direct path should fail closed to copied YUV when the port is missing/invalid, rather than silently using the numeric ID.
2. **Pre-serialization frame lifetime:** AppleVTDecoder's alternate OutputFrame branch wraps CVPixelBufferGetIOSurface(aImage) in an IOSurfaceRef and constructs MacIOSurfaceImage; it does not retain the CVPixelBufferRef itself in that branch. MacIOSurface increments the IOSurface use count, and the port is created later by TextureData::Serialize(). Verify the VideoToolbox pool cannot recycle the frame between callback return and successful port creation/transfer.
3. **10-bit Y-plane import:** the iOS BindTexImage patch uses GL_LUMINANCE for plane 0 for both 8-bit NV12 and 10-bit P010, while the WebRender resource descriptor for P010 declares R16. The chroma plane uses RG16. Verify the EAGL IOSurface import's actual internal format and shader sampling on device; do not assume this mapping is correct solely because the source compiles.
4. **Frame-specific GL texture churn:** RenderMacIOSurfaceTextureHost lazily creates one or two GL texture handles per RenderTextureHost and retains them until host destruction or GL-context change. Determine whether the video pipeline reuses TextureHost/RenderTextureHost objects across frames or creates/destroys them per frame; the latter could cause repeated glGenTextures/glDeleteTextures and add compositor overhead.
5. **GPU completion and port lifetime:** confirm the descriptor's port and the RenderTextureHost's MacIOSurface reference remain alive through the renderer's final use of the frame, including asynchronous GPU work after Unlock().
6. **Format coverage:** the decoder output configuration requests NV12/P010, but validate actual output OSType, IOSurface plane count, plane dimensions, range, YUV matrix, primaries, transfer function, and HDR attachments on supported devices.
7. **Hardware decode reporting:** the existing AppleVTDecoder patch still skips VTSessionCopyProperty on iOS versions before 17, leaving mIsHardwareAccelerated at its default false value. That is an unknown/false-negative reporting risk, not proof that the decoder is software.
8. **Workload applicability:** this route only applies when the page uses Gecko's native Apple VideoToolbox decoder path. A live stream rendered by JavaScript/WASM into WebGL Canvas may bypass AppleVTDecoder entirely; the user's earlier canvas observation is not enough to identify the source decoder.

### 24.6 Corrected evidence status

- Reynard 0.24.3 includes a physical-device UIKit IOSurface output selection: **Patch-audited**
- UIKit IOSurface Mach-port descriptor transport: **Patch-audited**
- ImageBridgeParent UIKit descriptor acceptance: **Patch-audited**
- TextureHostOGL UIKit factory route: **Patch-audited**
- EAGL IOSurface import via EAGLContext::texImageIOSurface: **Patch-audited**
- RenderMacIOSurfaceTextureHost iOS Texture2D and import-failure handling: **Patch-audited**
- Build script applies all overlay patches recursively: **Source-audited**
- Overlay patch base indices match the pinned Gecko source for the core files inspected: **Verified for the inspected patch set**
- Patch application in a fresh complete checkout: **Not yet executed in this audit**
- Successful compile/link: **Not verified**
- Runtime selection on an actual iPhone: **Not verified**
- NV12/P010 visual correctness and stability: **Not device-verified**
- Reduced CPU copies / lower thermal load: **Not measured**
- User's specific WebGL Canvas live stream uses AppleVTDecoder: **Unknown**

## 25. Revised next audit priority

Do not design a second parallel CVOpenGLESTextureCache importer yet. First audit the implementation already present in the Reynard overlay:

1. Verify the 0.24.3 patch series against the exact Gecko pin and inspect all relevant patch hunks as one combined diff.
2. Trace VideoData/ImageContainer/TextureClient frame ownership from AppleVTDecoder callback through TextureHost finalization and RenderThread deferred destruction.
3. Determine whether the IOSurfacePort failure fallback to surfaceId is safe or must fail closed on iOS.
4. Verify EAGL import format correctness, especially P010 luma plane and OpenGL ES context version.
5. Determine per-frame TextureHost/GL texture allocation and recycling behavior.
6. Only after these audits, decide whether small targeted source fixes are justified. Keep direct IOSurface mode opt-in and preserve copied-YUV fallback. No build yet.


## 26. Video frame ownership reveals a likely per-frame GL texture allocation path

The existing direct IOSurface path avoids copying decoded YUV planes into Gecko-owned CPU memory, but it is not allocation-free. The pinned source shows a likely per-frame TextureClient / TextureHost / GL texture lifecycle for asynchronous video images.

### 26.1 One MacIOSurfaceImage owns one cached TextureClient

AppleVTDecoder's direct OutputFrame branch creates a new MacIOSurfaceImage for each decoded VideoData frame. MacIOSurfaceImage::GetTextureClient() lazily creates and stores a TextureClient using MacIOSurfaceTextureData::Create(), with TextureFlags::DEFAULT (or DRM_SOURCE for protected content). This is not a TextureClientRecycleAllocator path and the flags do not request RECYCLE.

### 26.2 ImageClientSingle tracks the current image serial and removes old textures

For asynchronous ImageContainer usage, EnsureImageClient() creates an ImageClient through ImageBridge. The IMAGE compositable factory creates ImageClientSingle. ImageClientSingle::UpdateImage():

- obtains each current Image's TextureClient;
- matches existing buffers by Image::GetSerial();
- adds the current TextureClient to the compositable and forwards it;
- replaces its mBuffers list with the new current-image list;
- calls RemoveTexture() for buffers no longer present.

Because AppleVTDecoder creates a new MacIOSurfaceImage for each output frame, the image serial changes and the new image normally supplies a new TextureClient. The previous texture is removed from the ImageClient's current set. The host-side object is still subject to compositor/WebRender reference lifetime; removal does not imply immediate destruction while a submitted frame is still in use.

### 26.3 RenderMacIOSurfaceTextureHost allocates GL texture names lazily per host

Each MacIOSurfaceTextureHostOGL::CreateRenderTexture() creates a new RenderMacIOSurfaceTextureHost and registers it with RenderThread. That render host starts with mTextureHandles all zero. On its first Lock(), it calls glGenTextures and imports the IOSurface plane(s). The texture handles are retained for that RenderTextureHost's lifetime; Unlock() is a no-op. When the render host is destroyed, DeleteTextureHandle() deletes the GL texture names on its GL context.

**Likely consequence:** if the normal asynchronous video path creates a new TextureHost/RenderTextureHost for each MacIOSurfaceImage frame, it will also create one GL texture for single-plane formats or two for NV12/P010 on first use of each frame, then delete them after frame retirement. That is avoidable object churn compared with reusing a small GL texture-name pool, although the IOSurface backing itself remains zero-copy. The source trace makes this a concrete optimization candidate, not yet a measured bottleneck.

### 26.4 Safety constraints for any texture-name reuse

A texture-name pool must not cause an IOSurface from frame N+1 to overwrite a GL texture still sampled for frame N. Reuse must wait for WebRender's render-completion/host-retirement path, not merely the end of Lock/Unlock or receipt of the next decoder callback. Context changes/loss must invalidate the pool, and plane count, pixel format, bit depth, and texture target must be part of compatibility checks.

A safer first experiment would be aggregate counters for per-frame TextureHost creation, RenderTextureHost creation, glGenTextures, glDeleteTextures, IOSurface import failures, and in-flight host count. Avoid per-frame logging. Compare native IOSurface and copied-YUV modes on the same device and stream before deciding whether a reuse pool is worthwhile.

### Evidence status

- New MacIOSurfaceImage per direct AppleVTDecoder OutputFrame: **Source-audited**
- Per-image cached TextureClient with DEFAULT/DRM_SOURCE flags: **Source-audited**
- ImageClientSingle creates/forwards current image textures and removes old serials: **Source-audited**
- RenderTextureHost owns lazy GL texture handles and deletes them on destruction/context change: **Source-audited**
- New GL texture allocation per presented video frame under normal async ImageClientSingle route: **Strong source-based inference; exact runtime cadence not instrumented**
- GL texture-name reuse would reduce measured heat: **Not established**
- GPU completion must precede safe reuse: **Required lifetime constraint**
- Source patches: **None**
- Full build: **Not started**
- Device A/B and thermal measurements: **Not performed**

## 27. Next audit

1. Confirm the production iOS video ImageContainer is asynchronous and uses ImageClientSingle in the Reynard embedder.
2. Trace RemoveTextureFromCompositable through host-side removal, AsyncImagePipelineManager hold/release, TextureHost finalization, and RenderThread deferred destruction.
3. Determine whether the current pipeline already amortizes GL texture creation through a lower-level driver/IOSurface cache despite per-host GL texture names.
4. Audit whether the native IOSurface import path has a valid GPU synchronization primitive for VideoToolbox writes before sampling; the current descriptor's optional fencesHolderId is usually Nothing in MacIOSurfaceTextureData::Serialize().
5. Keep this as an audit-only candidate until counters and physical-device A/B data show allocation churn is material. No build yet.


## 28. Frame retirement, RenderThread destruction, and synchronization audit

This section traces the pinned Gecko source at `33d569888c777e03a147c8318550602589eca55d`, then accounts for the Reynard 0.24.3 overlay where it changes the IOSurface path. It narrows several lifetime questions, but does not establish the actual ImageContainer mode selected by every iOS playback instance.

### 28.1 ImageBridge is asynchronous only when the supplied ImageContainer is constructed that way

The pinned `ImageContainer` constructor sets `mIsAsync` from `Mode::ASYNCHRONOUS` and immediately calls `EnsureImageClient()`. `EnsureImageClient()` creates an ImageClient through ImageBridge. `SetCurrentImages()` calls `ImageBridgeChild::UpdateImageClient()` only when `mIsAsync` is true. The IMAGE compositable factory creates `ImageClientSingle`, whose `UpdateImage()` forwards the current image TextureClient and removes textures belonging to images no longer in the current set.

The AppleVTDecoder receives an ImageContainer from its caller; it does not itself choose the ImageContainer mode. The pinned `dom/media/mediaelement/HTMLMediaElement.cpp` callsite `HTMLMediaElement::GetVideoFrameContainer()` explicitly constructs the VideoFrameContainer with `ImageUsageType::VideoFrameContainer` and `ImageContainer::ASYNCHRONOUS`. Thus ordinary Gecko HTMLMediaElement video playback is source-confirmed to select the asynchronous ImageBridge/ImageClientSingle route on this pinned source. This conclusion does not automatically apply to the user's earlier WebGL Canvas live player, WebCodecs, JS/WASM decode, or custom app-specific rendering paths.

### 28.2 Removing a texture from ImageClient does not directly destroy the WebRender frame

The pinned parent-side `OpRemoveTexture` handler obtains a strong `RefPtr<TextureHost>` and calls `CompositableHost::RemoveTextureHost()`. This removes the texture from that compositable's active set; it is not itself a command to immediately free the host or its RenderTextureHost.

For WebRender async-image pipelines, `AsyncImagePipelineManager::UpdateImageKeys()` retains the current `TextureHost`. When a new texture replaces it, the previous current texture is released from that slot, but the image-pipeline lifetime holder retains the texture according to its deferred-deletion policy. `TextureHost::NeedsDeferredDeletion()` defaults to true. `WebRenderTextureHost::NeedsDeferredDeletion()` delegates to the wrapped host, so the MacIOSurface host follows the default true behavior.

The manager places such hosts in `mTextureHostsUntilRenderCompleted`. On pipeline render notification, it moves eligible hosts to `mTexturesInUseByGPU` paired with the corresponding rendered-frame ID. `CheckForTextureHostsNotUsedByGPU()` releases them only after `mLastCompletedFrameId` has reached that frame ID. This is a real render-completion lifetime barrier, not merely a next-frame or Lock/Unlock assumption.

### 28.3 RenderTextureHost destruction is deferred to the RenderThread

The MacIOSurface host creates and registers a `RenderMacIOSurfaceTextureHost` with a unique external-image ID. When the TextureHost is finalized, `TextureHost::Finalize()` calls `MaybeDestroyRenderTexture()`, which unregisters that external image.

If unregistering happens off the RenderThread, `RenderThread::UnregisterExternalImage()` removes the map entry, stores a strong reference in `mRenderTexturesDeferred`, and posts `DeferredRenderTextureHostDestroy` to the RenderThread. The RenderMacIOSurfaceTextureHost destructor then deletes its GL texture handles and releases its retained `MacIOSurface`.

Consequently, the intended normal async-image path has two distinct lifetime protections:
- AsyncImagePipelineManager keeps the TextureHost alive until WebRender reports the corresponding frame completed.
- RenderThread defers RenderTextureHost destruction to its own thread, where GL texture deletion and final MacIOSurface release occur.

The IOSurface Mach send right is held by the SurfaceDescriptor stored in MacIOSurfaceTextureHost. The RenderMacIOSurfaceTextureHost separately owns a retained MacIOSurface reference. Therefore, when the TextureHost is finally released, the descriptor's port may be dropped while the RenderTextureHost's IOSurface reference still remains until its own deferred destruction. This is materially safer than assuming that RemoveTexture immediately releases the port or GL object.

### 28.4 The GL texture-name churn hypothesis is strengthened, but still conditional on runtime topology

Each MacIOSurfaceTextureHost creates its own RenderMacIOSurfaceTextureHost and registers it under a new external-image ID. The RenderMacIOSurfaceTextureHost starts with zero texture handles, lazily creates plane texture names on its first Lock(), retains them for that host's lifetime, and deletes them in its destructor or when the GL context changes. No reusable GL texture-name pool was found in this path.

Combined with the prior source trace (a new MacIOSurfaceImage and per-image TextureClient for each direct AppleVTDecoder output), this makes per-frame GL texture-name allocation/destruction a strong source-based inference when the asynchronous ImageClientSingle route is used. It is not a runtime count: repeated images, a different ImageContainer mode, alternate compositor topology, or other frame paths can change the observed cadence. Instrument aggregate host creations, GL names generated/deleted, and in-flight host count before implementing a pool.

### 28.5 The current Reynard descriptor explicitly carries no producer/consumer fence

The 0.24.3 patch to `MacIOSurfaceTextureClientOGL.cpp` serializes `IOSurfacePort::FromSurface(...)` but passes `Nothing()` for `fencesHolderId`. It also sets `TextureData::Info::hasSynchronization = false`. The receiving host therefore does not register a fences-holder reference. `RenderMacIOSurfaceTextureHost::GetGpuFence()` returns null when the descriptor has no holder ID, and its Lock() path skips `GpuFence::ServerWait()`.

This is a confirmed absence of an explicit Gecko-carried GPU write fence on this path. It is not, by itself, proof of a race: VideoToolbox's output callback may already guarantee that decoding/writing of the returned CVPixelBuffer has completed before Gecko consumes it. That producer-side guarantee, and whether any platform-specific synchronization is implicit in the EAGL IOSurface import, still need authoritative source/API confirmation and device stress testing. Do not add an arbitrary wait or fence without proving the producer contract; that could add latency and power cost.

### 28.6 Port lookup fallback remains a fail-open correctness risk, not yet a proven defect

The Reynard receiver first calls `IOSurfacePort::GetSurface()`, but falls back to `MacIOSurface::LookupSurface(surfaceId,...)` when the port lookup fails. The descriptor producer retains the numeric ID for this fallback. Thus the port is preferred, not mandatory. If the receiver is cross-process and the port is invalid, the path can revert to ID-based lookup without the Mach-send-right lifetime semantics intended by the overlay.

The actual process topology for the user's iOS playback path is not yet established, and there is no runtime evidence that port creation or lookup fails. Keep this as a candidate for fail-closed behavior on the cross-process iOS path; do not change it until the same-process/GPU-process/CompositorBridge routing and fallback consequences are fully traced.

### 28.7 Updated evidence status

- ImageContainer ASYNCHRONOUS mode creates ImageClient and routes SetCurrentImages through ImageBridge: **Pinned-source audited**
- IMAGE compositable selects ImageClientSingle: **Pinned-source audited**
- Whether the actual Reynard iOS HTML-video ImageContainer is ASYNCHRONOUS: **Not yet established**
- RemoveTexture parent operation removes compositable ownership, not immediate host destruction: **Pinned-source audited**
- AsyncImagePipelineManager holds deferred TextureHosts until rendered-frame completion: **Pinned-source audited**
- MacIOSurface host inherits deferred-deletion behavior through WebRenderTextureHost: **Pinned-source audited**
- RenderThread defers external RenderTextureHost destruction to RenderThread: **Pinned-source audited**
- RenderMacIOSurfaceTextureHost retains MacIOSurface and deletes GL names at destruction/context change: **Pinned-source audited**
- One/two GL texture names allocated per decoded frame in the normal async route: **Strong conditional inference; not runtime-instrumented**
- Reynard serializer passes no fencesHolderId and declares no synchronization: **Overlay-patch audited**
- VideoToolbox callback's producer-write completion guarantee: **Not yet established**
- Mach-port failure fallback to numeric IOSurface ID: **Overlay-patch audited; process-specific risk not yet proven**
- Any source fix, patch application, build, device test, or thermal measurement from this audit: **None**

### 28.8 Next audit

1. Trace the iOS embedder callsite that constructs the ImageContainer supplied to VideoFrameContainer/AppleVTDecoder, and determine whether the user's HTML-video path is asynchronous.
2. Trace Reynard's ImageBridge/compositor startup to determine same-process versus GPU-process transport for the actual iOS configuration.
3. Verify the VideoToolbox callback contract for completed output buffers and the IOSurface/CVPixelBufferPool reuse guarantee when Gecko retains IOSurface rather than CVPixelBuffer.
4. Audit the EAGL IOSurface import's synchronization and format behavior, especially P010 plane 0.
5. Only then decide whether fail-closed port handling, a synchronization change, or a bounded GL texture reuse experiment is justified. No build yet.


### 28.9 Production HTMLMediaElement construction callsite confirmed

The pinned `dom/media/mediaelement/HTMLMediaElement.cpp` implementation of `HTMLMediaElement::GetVideoFrameContainer()` explicitly constructs a `VideoFrameContainer` with `ImageUsageType::VideoFrameContainer` and `ImageContainer::ASYNCHRONOUS`. This closes the prior uncertainty for standard HTMLMediaElement video: it is not merely a test-only async configuration. Together with `ImageContainer::EnsureImageClient()` and the IMAGE → `ImageClientSingle` factory, the standard HTML video path is source-traced through ImageBridge. The conclusion remains conditional on the actual player using Gecko's HTMLMediaElement; a WebGL canvas element by itself does not establish that.


## 29. Apple CoreVideo pool-reuse contract, Mach-port fallback, and P010 import

### 29.1 The current decoder retains IOSurface, not CVPixelBuffer

Pinned `AppleVTDecoder::OutputFrame()` obtains the backing surface with:

`CFTypeRefPtr<IOSurfaceRef>::WrapUnderGetRule(CVPixelBufferGetIOSurface(aImage))`

That retains the IOSurface reference according to the Core Foundation Get-rule. It then constructs `MacIOSurface`, whose constructor increments the IOSurface per-process use count and whose destructor decrements it. The MacIOSurface object is held by MacIOSurfaceImage and subsequently by the TextureClient/TextureHost path.

The code does **not** retain the originating CVPixelBufferRef in the resulting VideoData/Image. The VideoToolbox callback forwards the callback's image directly to OutputFrame; no CVPixelBufferRetain is visible in this path.

This alone is not enough to call it a bug. Apple's documented CoreVideo contract specifically describes how IOSurface sharing across processes prevents CVPixelBufferPool reuse: using `IOSurfaceCreateMachPort` and `IOSurfaceLookupFromMachPort` lets CoreVideo/IOSurface handle pool safety, while passing IOSurface IDs does not. This is directly relevant to the Reynard overlay's Mach-port descriptor addition.

### 29.2 The Mach-port path is a correctness feature, not just a lifetime convenience

Apple's `CVPixelBufferCreateWithIOSurface` documentation explicitly warns that a CVPixelBufferPool must not reuse a pixel buffer whose IOSurface is still in use by another process. It states that CoreVideo and IOSurface handle this when sharing with `IOSurfaceCreateMachPort` + `IOSurfaceLookupFromMachPort`, but not when passing IOSurface IDs.

The Reynard overlay follows the safe documented mechanism in the normal case:
- sender serializes an `IOSurfacePort` created with `IOSurfaceCreateMachPort`;
- receiver first calls `IOSurfaceLookupFromMachPort` through `IOSurfacePort::GetSurface()`;
- receiver creates a retained MacIOSurface from the returned IOSurfaceRef.

However, the receiver helper explicitly falls back to `MacIOSurface::LookupSurface(surfaceId,...)` if the Mach-port lookup fails. The serializer also returns true without checking that `IOSurfaceCreateMachPort` produced a valid send right. Thus the ID fallback can bypass the exact pool-reuse protection Apple documents.

This elevates the fallback from a theoretical ownership concern to a documented cross-process pool-safety risk **if this descriptor crosses process boundaries and the Mach-port path fails**. Whether the actual Reynard iOS topology crosses a process boundary on the relevant configuration remains to be confirmed. Do not remove the fallback blindly: first establish topology and define a safe failure mode. For a cross-process route, the preferred design is fail-closed (reject the IOSurface frame and use the existing copied-YUV path) when the required Mach port cannot be created or resolved; do not silently downgrade to ID-only sharing.

### 29.3 CVPixelBuffer retention versus IOSurface port

Retaining CVPixelBufferRef for the entire displayed-frame lifetime could also prevent its pool object from being returned while the frame is in use, but it adds another CoreVideo object reference and may extend pool occupancy. Apple's documented Mach-port mechanism is specifically intended to protect cross-process IOSurface-backed CVPixelBufferPool reuse without relying on a raw IOSurface ID. Before adding a CVPixelBufferRef field to every VideoData frame, test the current Mach-port path under a high-frame-rate pool-reuse stress test and confirm the process topology. Do not add both mechanisms without evidence; doing so can increase decoder pool pressure and memory residency.

The VideoToolbox callback documentation says the decompressor may still reference the returned imageBuffer when `kVTDecodeInfo_ImageBufferModifiable` is not set. Gecko does not modify the returned buffer in the IOSurface branch; it only creates a retained IOSurface view for rendering. This callback note is not itself a guarantee of the buffer's lifetime after the callback returns, so the pool-reuse protection above remains important.

### 29.4 P010 EAGL import: exact format mapping

The Reynard 0.24.3 `MacIOSurface.cpp.patch` adds an iOS EAGL import path. For NV12 it selects:
- Y plane: `GL_LUMINANCE`, `GL_UNSIGNED_BYTE`
- UV plane: `GL_RG8` internal format, `GL_RG` format, `GL_UNSIGNED_BYTE`

For P010 it selects:
- Y plane: `GL_LUMINANCE`, `GL_UNSIGNED_SHORT`
- UV plane: `GL_RG16` internal format, `GL_RG` format, `GL_UNSIGNED_SHORT`
- `aOutReadFormat` reports `SurfaceFormat::P010`

This is an intentional legacy-luminance representation for the Y plane, not an `R16` import. The 10-bit IOSurface itself is recognized by `MacIOSurface::SurfaceFormatForPixelFormat()` as P010, and the EAGL import uses 16-bit component types. The source does not establish that this is incorrect: EAGL's `texImageIOSurface` API is a platform-specific IOSurface import and should not be judged solely by generic WebGL texture format rules. Conversely, there is no device evidence here proving that all iOS 15/16 EAGL drivers accept this exact P010 mapping and sample it correctly.

Keep P010 as a targeted device-validation item: test 10-bit limited/full-range patterns, neutral chroma, gradients, HDR transfer/primaries, plane dimensions/strides, and compare against the software-copy path. Do not change the format mapping based only on the apparent GL_LUMINANCE versus R16 difference.

### 29.5 Updated evidence and proposed disposition

- OutputFrame retains IOSurface via Get-rule, not CVPixelBufferRef: **Pinned-source audited**
- MacIOSurface increments/decrements IOSurface use count: **Pinned-source audited**
- Apple documents Mach-port sharing as the CVPixelBufferPool-safe cross-process path and explicitly excludes raw IOSurface IDs: **Apple API documentation confirmed**
- Reynard serializes Mach port but does not check for an invalid port before returning success: **Overlay-patch audited**
- Reynard receiver falls back to numeric IOSurface ID after port lookup failure: **Overlay-patch audited**
- ID fallback can bypass documented cross-process pool-reuse safety: **Documented conditional risk**
- Actual iOS process topology for this build: **Not yet established**
- P010 mapping is GL_LUMINANCE/UNSIGNED_SHORT for Y and GL_RG16/UNSIGNED_SHORT for UV: **Overlay-patch audited**
- P010 mapping is wrong or visually inaccurate: **Not established**
- CVPixelBuffer retention patch justified now: **No; first validate Mach-port path and pool behavior**
- Fail-closed cross-process fallback: **Strong candidate after process topology confirmation**
- Any source code change, patch application, build, device test, or thermal measurement in this audit: **None**

### 29.6 Next audit

1. Establish the actual iOS ImageBridge/compositor process topology for Reynard's build configuration and confirm whether the IOSurface descriptor crosses a process boundary.
2. Inspect the exact IOSurfacePort serialization/deserialization failure handling and add static validation for invalid send rights before deciding a fail-closed implementation.
3. Trace the iOS decoder's actual VideoToolbox output pixel formats and determine whether P010 is reachable in the user's playback workload.
4. Design a device test that rapidly reuses decoder output surfaces while the compositor intentionally lags; compare port-based transport with the existing copy fallback and verify frame integrity.
5. Keep the current patch set unchanged until these conditions are known. No build yet.


## 30. iOS child-process and ImageBridge topology audit

### 30.1 The Reynard iOS build explicitly enables content-process prelaunch

The 0.24.3 overlay patch to `mobile/ios/app/mobile.js` adds:

`pref("dom.ipc.processPrelaunch.enabled", true);`

It also retains the content-process sandbox preference. The app's Swift `GeckoRuntimeImpl.childProcessDidStart(withPID:processType:)` callback receives the child PID and process type and posts a notification. The runtime API exposes both `main(...)` and `childMain(xpcConnection:process:)`, and the app's Gecko child-process launcher patch uses `NSExtensionProcess::StartProcess(isContent, ...)` for iOS child processes. The iOS build therefore is not accurately described as inherently single-process.

### 30.2 ImageBridge explicitly supports three distinct topologies

The pinned `ImageBridgeParent.cpp` provides:
- `CreateSameProcess()`, creating the parent endpoint in the current process;
- `CreateForContent()`, binding an ImageBridge endpoint from a content process;
- `CreateForGPUProcess()`, binding an ImageBridge endpoint in the GPU process.

The Reynard overlay also changes `ImageBridgeParent::AllocPTextureParent()` to accept `SurfaceDescriptorMacIOSurface` under `XP_IOS`. This is a concrete indication that the iOS IPC receiver path is intentionally supported, not an accidental uncompiled code branch.

The overlay's iOS `GPUProcessManager` changes also add UIKit support to the remote compositor/controller route, and the iOS child launcher distinguishes content child processes from other child types. Thus both content→parent-compositor and content→GPU-compositor routes are architecturally supported. The exact route active in a given run still depends on runtime process selection and GPU-process availability.

### 30.3 Consequence for Mach-port fallback

Combining:
- iOS content-process prelaunch enabled in mobile.js;
- iOS child processes launched through NSExtension;
- ImageBridge's explicit `CreateForContent()` endpoint;
- iOS acceptance of `SurfaceDescriptorMacIOSurface` in ImageBridgeParent;
- Apple's documented CVPixelBufferPool cross-process rule for Mach ports versus numeric IOSurface IDs;

the numeric-ID fallback must be treated as a real cross-process correctness risk, not a generic portability concern. The normal Mach-port path is the intended safe path. If port creation or lookup fails, silently switching to numeric ID may expose the decoder's IOSurface to pool reuse while the compositor still has it in flight.

The exact runtime topology is not proven solely by build configuration. Reynard already has a child-process-start callback with PID/processType; use that existing event plus a minimal one-time diagnostic of the ImageBridge endpoint process IDs to establish the actual route. Avoid per-frame logging.

### 30.4 Proposed fix direction, not yet implemented

Once runtime verification confirms that the direct IOSurface descriptor is crossing from content to compositor/GPU process, the safe policy should be:
1. Validate the Mach send right at serialization time; if creation failed, do not emit a descriptor that claims successful direct IOSurface transport.
2. On the receiving process, require `IOSurfaceLookupFromMachPort` success for the cross-process path.
3. If the port is absent or lookup fails, reject this direct frame and use a safe copied-YUV fallback (or propagate a controlled frame failure that triggers that fallback).
4. Keep numeric IOSurface ID lookup only for a separately proven same-process path, if that path still needs it.
5. Count port creation/lookup failures in aggregate diagnostics; do not log each frame.

Do not yet apply this change: first verify whether the actual iOS runtime sends this descriptor through a cross-process ImageBridge and determine how to route a rejected MacIOSurface frame back into the existing software-copy fallback without destabilizing playback.

### 30.5 Updated evidence status

- iOS mobile.js enables content-process prelaunch: **Overlay-patch audited**
- iOS runtime exposes child process startup and reports PID/process type: **Application source audited**
- iOS child launch uses NSExtensionProcess and distinguishes content process: **Overlay-patch audited**
- ImageBridge has same-process, content-process, and GPU-process parent creation paths: **Pinned-source audited**
- Reynard allows MacIOSurface descriptors in iOS ImageBridgeParent: **Overlay-patch audited**
- Actual process IDs and active compositor endpoint for a particular playback session: **Not runtime-verified**
- Numeric-ID fallback under cross-process pool reuse: **Apple-documented conditional correctness risk**
- Fail-closed cross-process behavior: **Proposed, not implemented**
- Any source patch, patch application, build, device test, or thermal measurement: **None**

### 30.6 Next audit

1. Trace how iOS content process selection and GPU-process enablement are set for Reynard's exact runtime preferences; correlate with the existing child-process callback.
2. Trace the direct IOSurface failure route in `AppleVTDecoder::OutputFrame` and determine how a failed texture serialization can select copied YUV without losing the frame.
3. Audit `IOSurfacePort` send-right validity, serialization, IPC copy/destruction and lookup failure behavior end-to-end.
4. Finish EAGL P010 import validation and identify which 10-bit formats VideoToolbox actually emits on supported devices.
5. Only after the remaining audits, implement the smallest fail-closed and diagnostic changes. No build yet.


## 31. Mach-port failure propagation and the real CPU-copy fallback boundary

### 31.1 The sender currently reports serialization success unconditionally

The 0.24.3 `MacIOSurfaceTextureClientOGL.cpp.patch` changes `MacIOSurfaceTextureData::Serialize()` to embed `IOSurfacePort::FromSurface(mSurface->GetIOSurfaceRef())`, but still unconditionally returns `true`. `IOSurfacePort::FromSurface()` wraps the raw `IOSurfaceCreateMachPort()` result in `UniqueMachSendRight`; the overlay does not test whether the resulting send right is valid before reporting success.

The `IOSurfacePort.cpp.patch` itself only adds constructors/copy semantics and retains the existing `GetSurface()` behavior. It does not add a validity predicate, creation error, or serialization failure handling. The `ParamTraits::Write()` patch retains and writes the send right, but does not reject a null right. Therefore an invalid/null port can be carried in a descriptor that the sender has declared successfully serialized.

### 31.2 Receiver lookup failure is not converted into a CPU-copy frame

The receiver overlay's helper first attempts `aDescriptor.surfacePort().GetSurface()`; if it fails, it falls back to `MacIOSurface::LookupSurface(surfaceId,...)`. If that fallback also fails, the TextureHost is still constructed with `mSurface == nullptr` and only emits a critical diagnostic. Its normal resource update path asserts `mSurface`; there is no conversion of that already-created VideoData frame into a copied YUV image at this point.

This is an important architectural boundary: the CPU-copy alternative exists in `AppleVTDecoder::OutputFrame()` only in the earlier `mUseSoftwareImages` branch. That branch locks the CVPixelBuffer planes and calls `VideoData::CreateAndCopyData()`. The IOSurface branch instead constructs `MacIOSurfaceImage` and `VideoData::CreateFromImage()`. A failure much later during TextureData serialization or TextureHost lookup cannot simply jump back into the earlier decoder branch.

### 31.3 What a correct fail-closed design must do

A naive change from ID fallback to `return false` in `Serialize()` would prevent unsafe ID-only sharing, but it would not automatically produce a CPU-copied frame. It may instead make texture forwarding fail, causing a missing/dropped frame or an ImageClient update failure. That is safer than displaying a potentially recycled surface, but it is not a complete playback fallback.

The correct design must make the transport capability decision before committing the frame to the zero-copy-only image route, or preserve a second safe representation:
- At decoder output time, determine whether the IOSurface can be exported through a valid Mach send right for the selected compositor topology.
- If export is unavailable, construct the copied-YUV VideoData through the existing CPU-copy branch for that frame.
- If the selected process topology is same-process and ID lookup is deliberately retained, prove that path independently and do not let a failed cross-process port silently enter it.
- If late receiver lookup still fails despite successful send-right creation, report a controlled frame/transport failure and ensure the media pipeline can request/reconstruct a safe copy; do not claim this recovery exists until traced end-to-end.

Because creating a Mach port per frame has a cost and requires knowing the target IPC route, avoid adding a duplicate probe port and then creating a second serialization port. Prefer a single owned port object created once and passed with the frame/descriptor, with clear ownership and a tested fallback decision.

### 31.4 No-fence status is independent from the Mach-port lifetime issue

The port prevents premature cross-process CVPixelBufferPool reuse; it does not establish producer/consumer GPU execution ordering. The overlay still sets `hasSynchronization = false`, serializes `fencesHolderId = Nothing()`, and the RenderMacIOSurface host has no Gecko fence to wait on. Keep these as two separate correctness questions:
- Port lifetime protects the IOSurface backing from unsafe pool reuse across processes.
- A GPU fence or VideoToolbox callback completion contract protects read/write ordering.

Do not treat the Mach port as a substitute for a GPU fence, or add a GPU wait as a substitute for the pool-lifetime guarantee.

### 31.5 Updated evidence status

- `IOSurfaceCreateMachPort()` result is wrapped but not validity-checked by the overlay: **Overlay-patch audited**
- `MacIOSurfaceTextureData::Serialize()` returns true regardless of port validity: **Overlay-patch audited**
- Receiver retries numeric ID lookup after port lookup failure: **Overlay-patch audited**
- Failed ID lookup leaves TextureHost with null surface; no CPU conversion occurs in this receiver path: **Overlay-patch/source audited**
- CPU-copy fallback is selected earlier by `mUseSoftwareImages` in AppleVTDecoder::OutputFrame: **Pinned-source audited**
- Late serialization/receiver failure automatically reconstructs copied YUV: **Not present in the traced path**
- Simply returning false from Serialize would guarantee a copied fallback: **False; not established and likely only fails texture forwarding**
- Correct fail-closed implementation requires an earlier transport-capability decision or a preserved copy representation: **Design conclusion**
- Any implementation, build, device test, or thermal measurement: **None**

### 31.6 Next audit

1. Trace `TextureClient::InitIPDLActor`, `CompositableClient::AddTextureClient`, and the ImageBridge send/receive failure path to identify exactly how a false Serialize result propagates.
2. Determine whether a valid Mach send right can be created at decoder output time without duplicate per-frame export cost, and how it is transferred to the later TextureClient serialization stage.
3. Trace how `mUseSoftwareImages` is selected and whether it can safely become a per-frame fallback decision without changing decoder selection or color fidelity.
4. Inspect the precise iOS ImageBridge topology selection and confirm the endpoint receiving these descriptors.
5. No code changes or build until a complete frame-preserving failure design is proven.


### 31.7 Exact propagation if Serialize() is changed to fail

The pinned `TextureClient::InitIPDLActor(CompositableForwarder*)` calls `ToSurfaceDescriptor()` before creating the Texture actor. `ToSurfaceDescriptor()` returns the result of `TextureData::Serialize()`. `CompositableClient::AddTextureClient()` returns the result of `InitIPDLActor()`.

In `ImageClientSingle::UpdateImage()`, a false `AddTextureClient(texture)` immediately returns false. The caller `ImageBridgeChild::UpdateImageClient()` invokes `client->UpdateImage(aContainer)` but does not inspect or propagate its boolean result. Therefore, changing the MacIOSurface serializer to return false on an invalid Mach port would stop the texture from being forwarded, but it does not route the frame back through AppleVTDecoder's earlier software-image branch. The failure would be an ImageBridge image-update failure (likely a missing/stale frame until a later successful update), not a proven CPU-copy fallback.

This confirms that the frame-preserving fallback must be decided before ImageClientSingle serializes the texture, or the media/ImageContainer API must be deliberately extended to replace the failed IOSurfaceImage with a copied image. The former is the smaller architectural change if the sender can create and retain a single valid Mach port early enough; however, it still requires a precise ownership handoff from decoder output through MacIOSurfaceImage to TextureData serialization.

### 31.8 Failure-path status refined

- Serialize false → TextureClient::InitIPDLActor returns false: **Pinned-source audited**
- AddTextureClient returns false to ImageClientSingle: **Pinned-source audited**
- ImageClientSingle::UpdateImage returns false: **Pinned-source audited**
- ImageBridgeChild::UpdateImageClient ignores the UpdateImage boolean result: **Pinned-source audited**
- Serializer failure triggers CPU-copy decoder fallback: **Not present**
- Serializer failure is guaranteed to reject the media frame visibly: **Not established; the update result is not propagated here**
- Correct fix needs early port validation/ownership transfer or explicit image replacement: **Confirmed design requirement**


## 32. Early Mach-port ownership handoff and the hidden format constraint on per-frame fallback

### 32.1 The current port is created too late and too often at the wrong layer

The Reynard overlay currently calls `IOSurfacePort::FromSurface(mSurface->GetIOSurfaceRef())` inside `MacIOSurfaceTextureData::Serialize()`. This means:
- The VideoData and MacIOSurfaceImage have already been committed to the IOSurface path before port creation is attempted.
- Port creation is deferred until ImageClient asks the image for its TextureClient and TextureClient serializes its TextureData.
- The TextureData currently stores only `RefPtr<MacIOSurface> mSurface`; it has no retained port member.
- Every serialization call creates a new send right. The common first-serialization path is likely once per image, but actor recreation/re-serialization may create another one; this is not yet runtime-counted.

The clean ownership chain to investigate is:
`AppleVTDecoder::OutputFrame()` creates one IOSurfacePort → `MacIOSurfaceImage` retains it → `MacIOSurfaceTextureData` receives/retains it → descriptor serialization retains/transfers that same capability. This avoids creating a throwaway probe port and a second port in Serialize(). It also makes the early failure decision possible.

### 32.2 The pinned UniqueMachSendRight supports an explicit validity check

Pinned `mfbt/UniquePtrExtensions.h` defines `UniqueMachSendRight` as a `UniquePtr<mach_port_t, MachSendRightDeleter>`. Its `MachPortHelper` treats `MACH_PORT_NULL` as the null value; `UniquePtr` therefore supports checking the wrapped send right against null. `IOSurfacePort` currently exposes no `IsValid()` helper, but a narrow helper can be added without changing ownership semantics.

`IOSurfacePort::FromSurface()` currently wraps `IOSurfaceCreateMachPort()` directly and does not check for `MACH_PORT_NULL`. `GetSurface()` then calls `IOSurfaceLookupFromMachPort(mPort.get())`; it returns an empty CFTypeRefPtr if lookup fails. A null/invalid send right therefore has a detectable state; the current overlay simply does not expose or act on it.

### 32.3 MacIOSurfaceImage is the natural capability handoff point

Pinned `MacIOSurfaceImage` already owns both:
- `RefPtr<MacIOSurface> mSurface`
- lazily-created `RefPtr<TextureClient> mTextureClient`

Its `GetTextureClient()` creates `MacIOSurfaceTextureData` from the surface. The overlay can be extended so the image also retains the already-created IOSurfacePort and passes it to TextureData. The existing TextureData is a good place to retain the same port through descriptor serialization. Other MacIOSurfaceImage producers (for example MediaData's image creation and tests) must be handled explicitly; they cannot be silently left with an invalid default port.

For the AppleVTDecoder direct-output route, the port must be created before `VideoData::CreateFromImage()` commits the frame to ImageContainer. If the port is invalid, the decoder can choose a safe copy representation for that output frame. The decoder is the narrowest layer that can make that decision while the original CVPixelBuffer is still available.

### 32.4 Critical discovery: current CPU-copy branch is not a drop-in fallback for the zero-copy session

The existing `AppleVTDecoder::CreateOutputConfiguration()` selects different VideoToolbox output formats depending on the decoder's immutable `mUseSoftwareImages` setting:
- Software-image mode requests `kCVPixelFormatType_420YpCbCr8Planar` (three separate Y, Cb, Cr planes) and does not request the IOSurface/OpenGL output attributes.
- Direct IOSurface mode requests bi-planar NV12 for 8-bit or bi-planar P010 for 10-bit, plus IOSurface properties and GL compatibility.

The existing `OutputFrame()` software-copy branch assumes exactly three planes (`MOZ_ASSERT(planes == 3)`) and copies Y, Cb, and Cr separately into `VideoData::YCbCrBuffer`. It cannot simply be entered when a Mach-port creation failure occurs in a session configured for NV12/P010: that session returns two planes, with interleaved CbCr. The current fallback would read the wrong plane layout and may assert or produce invalid data.

Therefore a real per-frame fallback requires a deliberate bi-planar copy/conversion path:
- NV12: copy the Y plane and de-interleave interleaved CbCr into the planar Cb/Cr representation expected by `VideoData::CreateAndCopyData()`.
- P010: preserve 10-bit sample alignment, byte stride, chroma order, range and bit depth while de-interleaving the interleaved 16-bit CbCr plane. Do not down-convert to 8-bit.
- Validate odd dimensions, per-plane width/height/stride, full vs limited range, BT.601/709/2020 matrix, transfer function, primaries and HDR metadata.
- Run the conversion only on the exceptional port-failure path; it is a correctness fallback, not the normal performance path.

An alternative is to create a second software decoder session, but that would add substantial session and synchronization complexity and is not justified without evidence that port creation failures occur in practice.

### 32.5 Recommended minimal design (not implemented)

1. Add an explicit `IOSurfacePort::IsValid()` (or equivalent) check based on the owned send right not being `MACH_PORT_NULL`.
2. Create the port exactly once in the AppleVTDecoder IOSurface output branch, while the original CVPixelBuffer and IOSurface are available.
3. Carry that port through MacIOSurfaceImage into MacIOSurfaceTextureData; Serialize must serialize the retained port and must not create a new one.
4. If port creation fails, route that frame through a new NV12/P010-to-planar copy helper. Keep the normal zero-copy path unchanged.
5. If a valid port is created but the receiver cannot resolve it, record a controlled transport failure. Do not silently use numeric ID for a cross-process route. A late receiver failure still needs a separately designed recovery path; early sender validation cannot guarantee receiver lookup success.
6. Retain numeric ID lookup only if runtime topology proves the relevant route is same-process and the policy explicitly allows it.

### 32.6 Status

- `UniqueMachSendRight` null validity representation: **Pinned-source audited**
- Port creation currently occurs in `MacIOSurfaceTextureData::Serialize()`: **Overlay-patch audited**
- MacIOSurfaceImage is the natural handoff object: **Pinned-source audited**
- Current software branch expects three-plane planar 4:2:0: **Pinned-source audited**
- Direct branch requests NV12/P010 bi-planar output: **Pinned-source audited**
- Existing CPU-copy branch can safely consume the direct session's NV12/P010 buffers unchanged: **False**
- Proposed NV12/P010 copy fallback: **Design only; not implemented or validated**
- Any compile/device/performance/thermal verification: **None**

### 32.7 Next audit

1. Trace ImageBridge and compositor process selection on the actual iOS runtime path, including same-process vs GPU/content process routes and GPU process restart behavior.
2. Inspect `VideoData::CreateAndCopyData()` and its planar image copy path for 10-bit P010 support, stride/alignment requirements, and metadata propagation; design the exceptional bi-planar conversion accordingly.
3. Verify how IOSurfacePort is copied into the IPDL message and released on both successful send and send failure; confirm that a retained port remains alive for the full IPC transit and GPU-use lifetime.
4. Only after these checks, decide whether to implement the narrow early-port handoff plus bi-planar fallback.


## 33. Copy fallback data contract and P010 conversion requirements

### 33.1 VideoData copy API expects three independent planes

Pinned `VideoData::CreateAndCopyData()` accepts `VideoData::YCbCrBuffer`, validates the Y/Cb/Cr planes and then builds `PlanarYCbCrData`. It copies through `PlanarYCbCrImage::CopyData()` unless a platform-specific alternate allocator path is selected. The buffer metadata carries:
- YUV matrix and color primaries;
- color depth;
- chroma subsampling;
- color range;
- transfer function and HDR metadata (through `VideoInfo`).

The current AppleVTDecoder software branch fills three plane pointers and byte strides, sets 4:2:0 subsampling, matrix, primaries and range, and calls this API. It is configured to request 8-bit planar output. Do not assume this existing code is a complete generic 10-bit P010 fallback.

### 33.2 The direct VideoToolbox session format is explicit

Pinned `CreateOutputConfiguration()`:
- For `mUseSoftwareImages == true`, requests `kCVPixelFormatType_420YpCbCr8Planar`.
- For direct IOSurface mode, requests NV12 8-bit or P010 10-bit according to color depth and range, and requests IOSurface backing plus graphics compatibility.

The Reynard overlay changes the UIKit physical-device branch to select direct mode when a non-software compositor is available. Consequently the session's output pixel format is fixed at session creation; changing a per-frame local boolean cannot turn a returned two-plane NV12/P010 buffer into the three-plane planar format expected by the existing software branch.

### 33.3 Safe exceptional conversion requirements

A fallback helper should build a temporary planar `YCbCrBuffer` view/copy from the original locked CVPixelBuffer:
- Copy luma row-by-row using its actual byte stride; do not assume stride equals width.
- NV12: de-interleave the UV plane into separate Cb and Cr planes, using the actual chroma plane stride and ceil-divided chroma dimensions.
- P010: treat samples as 16-bit containers, preserve the exact 10-bit bit alignment returned by VideoToolbox, and de-interleave 16-bit U/V samples without shifting or truncating. Verify whether this source is LSB- or MSB-aligned from the CoreVideo format contract and actual buffers; do not infer alignment from the EAGL texture upload representation.
- Set `mColorDepth`, `mChromaSubsampling`, matrix, primaries, range, transfer function and HDR metadata consistently with the original VideoToolbox frame.
- Keep the visible picture rectangle and coded dimensions distinct; handle odd dimensions and plane padding.
- Keep the CVPixelBuffer locked until the copy has completed, then unlock on every success/error path (RAII preferred).

The 10-bit path should first be validated against a known planar 10-bit reference and the direct EAGL P010 route, checking gradients, neutral chroma, range endpoints, BT.2020/PQ and HLG metadata. A visually plausible result is not enough to prove bit alignment and range correctness.

### 33.4 Why this matters to optimization scope

The Mach-port failure path should be extremely rare; the conversion exists as a correctness safety net, not a routine alternate decode mode. It must not cause the normal 60 fps zero-copy path to allocate planar CPU buffers or de-interleave every frame. The port should be created once, validity checked once, and only the failed frame should pay the CPU-copy cost.

### 33.5 Status

- `VideoData::CreateAndCopyData()` consumes three-plane YCbCr data and propagates color metadata: **Pinned-source audited**
- Current software session explicitly requests 8-bit planar 4:2:0: **Pinned-source audited**
- Direct session explicitly requests 8-bit NV12 or 10-bit P010: **Pinned-source audited**
- Existing software branch can consume NV12/P010 without conversion: **False**
- Correct 8-bit NV12 fallback conversion: **Design only**
- Correct 10-bit P010 fallback conversion and bit alignment: **Not yet proven**
- Runtime failure frequency and conversion cost: **Not measured**
- Implementation/build/device/thermal verification: **None**


## 34. ImageBridge process topology: same-process is conditional, not an iOS invariant

### 34.1 The ImageBridge child has three distinct initialization routes

Pinned `ImageBridgeChild.cpp` exposes:
- `InitSameProcess()`: creates an `ImageBridgeParent::CreateSameProcess()` and binds the child to that parent on the compositor thread. This is a same-process IPC actor pair (separate threads, same PID).
- `InitWithGPUProcess()`: binds to an endpoint supplied for the GPU process.
- `InitForContent()`: binds to an endpoint supplied to a content process. The endpoint's peer process is determined by the caller; this function itself does not prove same-process or GPU-process routing.

Thus the presence of an ImageBridge child does not establish which process owns its parent.

### 34.2 GPUProcessManager explicitly chooses local vs GPU-process ImageBridge

Pinned `GPUProcessManager::EnsureImageBridgeChild()`:
- If `mGPUChild == nullptr`, calls `ImageBridgeChild::InitSameProcess()`.
- If `mGPUChild` exists, creates `PImageBridge` endpoints between the GPU child and current process, sends the parent endpoint to the GPU process, and initializes the local child with `InitWithGPUProcess()`.

Pinned `GPUProcessManager::CreateContentBridges()` also creates compositor/ImageBridge endpoints for content processes. The selected endpoint's peer is a process boundary when the GPU process is active. GPU-process launch failure/restart can change this topology and trigger fallback to in-process compositing.

### 34.3 Reynard's iOS overlay enables a real child-process architecture but does not force GPU-process use

The Reynard 0.24.3 iOS preferences enable `dom.ipc.processPrelaunch.enabled=true`. Its iOS process-launcher overlay uses `NSExtensionProcess::StartProcess(isContent,...)`, with content vs non-content process type selection; the pinned Gecko runtime exposes child process start callbacks with PID and process type. The GPUProcessManager overlay adds UIKit support for UI compositor controller plumbing and iOS process foreground/background priority messages.

These changes establish that content and GPU child processes are architecturally supported on iOS. They do not, by themselves, prove that GPUProcess feature is enabled for every device/runtime or that a particular VideoToolbox frame crossed a process boundary.

### 34.4 Implication for IOSurfacePort policy

A global rule such as "all iOS descriptors are cross-process" or "all iOS descriptors are same-process" is unsupported. The policy must be based on the actual `TextureForwarder` / ImageBridge endpoint and peer PID for the specific TextureClient route:
- Same-process routes may be eligible for a narrowly scoped ID lookup if its safety assumptions are explicitly documented.
- Cross-process routes must require a valid capability-bearing IOSurfacePort; numeric ID fallback must not silently bypass the port.
- GPU-process crash/restart and actor re-creation must re-evaluate the current peer process and ensure old descriptors/ports are not reused on a different IPC channel.

Add one-time aggregate diagnostics for process type/PID and ImageBridge peer topology, not per-frame logs. A diagnostic should record whether the image path is same PID, content→GPU, or content→parent/compositor and count port creation/lookup failures.

### 34.5 Status

- `InitSameProcess()`, `InitWithGPUProcess()`, and `InitForContent()` are distinct routes: **Pinned-source audited**
- `EnsureImageBridgeChild()` selects same-process iff no GPU child exists: **Pinned-source audited**
- iOS overlay supports content/GPU child process launching: **Overlay-patch audited**
- iOS always uses a GPU process: **Not established**
- Actual runtime peer PID for the user's live-video path: **Not device-verified**
- Safe ID fallback scope can be finalized before runtime topology diagnostics: **No**
- No implementation/build/device/thermal verification: **None**

### 34.6 Next audit

1. Trace the exact `CreateContentBridges()` call site and content-process rendering initialization to identify which endpoint peer is selected for iOS content.
2. Trace how `TextureClient::InitIPDLActor()` chooses `GetTextureForwarder()` and how `CreateTexture()` sends the SurfaceDescriptor across the selected channel.
3. Trace GPU-process restart/reconnect and texture actor recreation to confirm when a new serialization occurs and whether the MacIOSurfaceImage/TextureClient can survive the old channel.
4. Continue the IOSurfacePort IPC serialization/destruction audit before any change to numeric-ID fallback.


## 35. Content-process ImageBridge endpoint is cross-process even without a GPU process

### 35.1 Exact parent-side endpoint construction

Pinned `ContentParent` calls `GPUProcessManager::CreateContentBridges(OtherEndpointProcInfo(), ...)` and sends the returned ImageBridge child endpoint to the content process through `SendInitRendering()`.

Pinned `GPUProcessManager::CreateContentImageBridge()` chooses:
- `parentInfo = mGPUChild->OtherEndpointProcInfo()` when a GPU child exists, then sends the parent endpoint to that GPU child with `SendNewContentImageBridge()`.
- `parentInfo = EndpointProcInfo::Current()` when no GPU child exists, then creates `ImageBridgeParent::CreateForContent()` in the browser parent process.

In both cases, the other endpoint is `aOtherProcess`, supplied by `ContentParent::OtherEndpointProcInfo()`. Thus a content-process ImageBridgeChild connects across a process boundary either to the GPU process or to the browser parent process. Disabling the GPU process does not turn the content-process ImageBridge into a same-PID route.

### 35.2 TextureClient uses the selected ImageBridge channel

The pinned `ImageClientSingle::UpdateImage()` calls `CompositableClient::AddTextureClient()`. For its ImageBridge forwarder, `TextureClient::InitIPDLActor(CompositableForwarder*)` obtains `aForwarder->GetTextureForwarder()`, serializes the SurfaceDescriptor, then calls `textureFwd->CreateTexture(...)`. The actor is associated with that forwarder/channel.

Therefore, when HTMLMediaElement decoding and its ImageContainer live in a content process, the IOSurface descriptor is serialized for the content→parent or content→GPU channel. This is a cross-process handoff even if GPUProcessManager falls back to in-process compositing in the browser parent.

### 35.3 Revised ID-fallback policy

The policy must distinguish the origin process of the TextureClient, not merely whether a GPU process is running:
- Content process → browser parent: cross-process; require a valid Mach send right.
- Content process → GPU process: cross-process; require a valid Mach send right.
- Browser parent → same-process ImageBridgeParent: same PID, but only for textures created in the browser parent process.
- Browser parent → GPU process: cross-process; require a valid Mach send right.

A content process must not use numeric IOSurface ID lookup as a fallback simply because the GPU process is disabled. This is a key refinement to the previous topology section.

### 35.4 Remaining runtime question

The source proves the topology once the media ImageContainer is owned by a content process. It does not yet prove which process owns the user's actual GeckoView page/session on a particular iOS device, whether the page's HTMLMediaElement decoder is instantiated in that process, or whether the live player bypasses this native media path entirely. Those remain runtime questions; one-time process PID/type diagnostics are still required.

### 35.5 Status

- ContentParent supplies the content-process endpoint info to CreateContentBridges: **Pinned-source audited**
- No-GPU path creates the ImageBridgeParent in browser parent process: **Pinned-source audited**
- GPU path creates the ImageBridgeParent in GPU process: **Pinned-source audited**
- Content-process ImageBridge descriptor handoff is cross-process in either configuration: **Pinned-source audited**
- Content-process numeric ID fallback is safe when GPU process is disabled: **False**
- Actual live-video decoder process and runtime path: **Not device-verified**
