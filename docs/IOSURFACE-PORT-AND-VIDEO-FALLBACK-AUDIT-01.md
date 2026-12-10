# IOSurfacePort and VideoToolbox Fallback Audit — 01

Date: 2026-12-10

## Scope and pinned source

- Gecko repository: `mozilla-firefox/firefox`
- Inspected Gecko revision: `33d569888c777e03a147c8318550602589eca55d`
- Reynard upstream patch set: `minh-ton/reynard-browser@0.24.3`
- Optimized project branch: `implementation/gecko-low-resource`
- This is a source audit only. No Gecko source patch, compile, IPA, or device test was performed.

## 1. IOSurfacePort creation and serialization

The Reynard 0.24.3 patch set changes `SurfaceDescriptorMacIOSurface` to carry both the legacy numeric `surfaceId` and an `IOSurfacePort`.

The primary TextureClient producer is `MacIOSurfaceTextureData::Serialize()`. It constructs the descriptor using:

- `mSurface->GetIOSurfaceID()`
- `IOSurfacePort::FromSurface(mSurface->GetIOSurfaceRef())`

The function then returns `true` unconditionally. `IOSurfacePort::FromSurface()` wraps the result of `IOSurfaceCreateMachPort()` in `UniqueMachSendRight`, but does not check whether the returned right is valid.

The Mach send-right RAII wrapper uses `MACH_PORT_NULL` as its empty state. A validity check can therefore be made before the descriptor is accepted for transport. The IPC ParamTraits copy/write path calls `RetainMachSendRight()`; that helper returns an empty right if retaining fails. The current patch does not propagate a serialization failure from that condition.

## 2. Receiver behavior and compatibility fallback

`MacIOSurfaceTextureHostOGL.cpp` first calls `aDescriptor.surfacePort().GetSurface()`. A successful import creates the `MacIOSurface` from the received IOSurface reference.

If that import fails, the current patch calls `MacIOSurface::LookupSurface(aDescriptor.surfaceId(), ...)`. Thus the numeric ID remains an active fallback, not merely an unused compatibility field.

Do not remove this fallback until the iOS cross-process capability path and every producer/consumer are verified. Conversely, do not treat the fallback as a proven safe CPU-copy path: it is another IOSurface lookup attempt.

## 3. VideoToolbox output formats and software path

The iOS output configuration distinguishes software-image and IOSurface-backed output:

- The software-image configuration requests `kCVPixelFormatType_420YpCbCr8Planar`.
- The hardware IOSurface configuration requests bi-planar NV12 for 8-bit output and bi-planar 10-bit output for 10-bit content, selecting full/video range variants.

`AppleVTDecoder::OutputFrame()`'s software-image branch reads three planes (Y, Cb, Cr). This matches the requested planar software output. The hardware branch wraps `CVPixelBufferGetIOSurface()` in a `MacIOSurface` and preserves the native IOSurface-backed frame.

Therefore, the existing three-plane software path must not be reused directly for an NV12/P010 frame when IOSurface import fails. A format-aware fallback would need to read the two-plane CVPixelBuffer correctly and convert/deinterleave its chroma representation into the destination representation expected by Gecko.

## 4. Existing copy helpers are not a complete NV12/P010 fallback

`MacIOSurfaceImage::SetData(PlanarYCbCrData)` allocates a destination IOSurface and copies planar Y/Cb/Cr input into packed/interleaved IOSurface planes, including NV12/P010 destination formats.

The separate `MacIOSurfaceImage::SetData(SourceSurface*)` path obtains a DataSourceSurface and performs RGB swizzling into a BGRA/BGRX IOSurface.

Neither function proves that an incoming native NV12/P010 CVPixelBuffer can be copied into a CPU-backed Gecko video frame after Mach-port import failure. The direction and representation of those conversions are different.

Any new fallback must preserve:
- Y and UV plane dimensions;
- independent source row strides;
- 8-bit versus 10-bit sample representation and P010 bit alignment;
- full versus video range;
- YUV matrix, color primaries, transfer function, and HDR metadata;
- CVPixelBuffer lock/unlock and frame lifetime on every success/error path.

## 5. Ownership and release boundaries

The inspected code exposes several distinct lifetimes:

1. `IOSurfacePort::GetSurface()` uses `IOSurfaceLookupFromMachPort()`; the lookup does not consume the send right.
2. `IOSurfacePort` copies retain an additional Mach send-right reference. Destruction of each `UniqueMachSendRight` releases its own reference.
3. `MacIOSurfaceTextureData` owns a `MacIOSurface` reference and releases it during deallocation/forget.
4. Remote video frame handles are separate from the embedded surface descriptor. `GPUVideoTextureData::Deallocate()` asks the remote media manager to deallocate the remote frame descriptor.
5. `RemoteMediaManagerParent` retains image and texture references by remote-frame handle and erases them when the deallocation message is received.
6. The compositor/VideoBridge/WebRender texture references can outlive the decoder's immediate output callback. They must not be shortened based only on decoder frame replacement.

A correct change must not equate remote-frame-handle deallocation with immediate safe destruction of every IOSurface/Mach reference.

## 6. Current optimized-branch patch inventory

The current `overrides/patches/dom/media/platforms/apple` directory contains Apple decoder capability/state and callback/flush ownership patches. The current override tree does not contain a coordinated IOSurfacePort descriptor, producer, receiver, or NV12/P010 fallback patch.

The existing audit `SURFACEDESCRIPTOR-MACIOSURFACE-CALLSITE-AUDIT-01.md` predates the inspected Reynard 0.24.3 IOSurfacePort patch integration and describes the numeric-only descriptor state. Treat that document as an earlier baseline inventory, not as a description of the patched 0.24.3 runtime.

## 7. Required next steps

1. Finish platform-dispatch audit for `TextureHostOGL.cpp`, `MacIOSurfaceTextureHostOGL`, WebRender's `RenderMacIOSurfaceTextureHost`, and all descriptor producers (video, SharedSurface, WebGPU).
2. Verify IPC serialization behavior when `RetainMachSendRight()` returns an empty right; ensure the sender can detect and handle failure before reporting successful serialization.
3. Design a native CVPixelBuffer readback/copy fallback for NV12 and P010, or retain the existing GPU route and fail the frame cleanly when the capability cannot be transferred. Do not silently use the numeric ID as a claimed CPU fallback.
4. Add validation for invalid Mach rights, import failure, two-plane and three-plane pixel formats, odd dimensions, padded row strides, 8/10-bit data, and all cleanup paths.
5. Preserve the existing compositor and WebRender reference lifetime until synchronization proves release is safe.
6. Only after source overlays and invariants pass should the unified iOS 15/16 compile and TrollStore packaging begin.

## 8. Follow-up: platform dispatch and complete producer inventory

The Gecko pinned source routes SurfaceDescriptorMacIOSurface through CreateTextureHostOGL() under XP_MACOSX. The OGL factory constructs MacIOSurfaceTextureHostOGL. The Reynard 0.24.3 receiver patch adds a local LookupSurface() helper which tries surfacePort().GetSurface() first and then falls back to surfaceId(). The earlier observation of an ID-only constructor was the unpatched Gecko baseline; the patch does replace that constructor initialization.

The upstream 0.24.3 patch inventory contains these relevant producer/consumer changes:

- MacIOSurfaceTextureData::Serialize() (layers/opengl/MacIOSurfaceTextureClientOGL.cpp.patch): adds IOSurfacePort::FromSurface(...).
- SharedSurface_IOSurface::ToSurfaceDescriptor() (gl/SharedSurfaceIO.cpp.patch): adds IOSurfacePort::FromSurface(...).
- MacIOSurfaceTextureHostOGL receiver (layers/opengl/MacIOSurfaceTextureHostOGL.cpp.patch): imports by port, then falls back to numeric ID.
- RenderMacIOSurfaceTextureHost.cpp.patch: changes GL texture target handling and checks texture creation failures; it does not change the descriptor producer.

A further producer was found in dom/webgpu/SharedTextureMacIOSurface.cpp. Its ToSurfaceDescriptor() still constructs SurfaceDescriptorMacIOSurface with the pre-port argument sequence. dom/webgpu/moz.build includes SharedTextureMacIOSurface.cpp whenever MOZ_WIDGET_TOOLKIT is either cocoa or uikit, so this is in the relevant iOS build source set. The Reynard 0.24.3 graphics patch inventory contains no corresponding WebGPU source patch. Since the descriptor schema patch inserts IOSurfacePort immediately after surfaceId, the unchanged WebGPU constructor call is incompatible with the new generated constructor signature and is a source-level compile blocker unless another patch or build exclusion not present in the inspected tree addresses it.

gfx/gl/GLBlitHelper.cpp and some legacy consumers still use numeric-ID lookup. These are separate same-process/legacy descriptor consumers and should be reviewed individually; they are not evidence that the cross-process TextureHost receiver ignores the new port. The VRManager / OpenVR paths likewise use numeric IDs in the inspected baseline and need classification against the supported iOS build configuration before being changed.

## 9. Revised producer/consumer assessment

- Mach-port receiver fallback: confirmed in the upstream receiver patch.
- TextureClient producer: port-aware patch exists.
- SharedSurface producer: port-aware patch exists.
- WebGPU producer: no port-aware patch found; old constructor call conflicts with the descriptor schema change.
- WebRender consumer: its patch changes texture target and error handling; it receives a MacIOSurface from the TextureHost and does not independently construct the descriptor.
- GLBlitHelper / VR consumers: still use numeric ID in the inspected Gecko baseline; platform/build reachability and same-process assumptions remain to be verified.
- IOSurfaceCreateMachPort() result validity: no producer-side validity check found in the inspected patches.
- Empty Mach right serialization: encoded as a valid null marker; sender-side validity gate still absent.

This is a source-level finding only. It has not yet been confirmed by an actual compiler run. Do not label the overall build as failed until a build is attempted; label this as a deterministic constructor-signature mismatch in the inspected source/patch combination.

## 10. IPC empty-right semantics and ownership correction

The pinned Gecko IPC implementation specializes ParamTraitsIPC<UniqueMachSendRight>. Its Write() first writes a boolean indicating whether the right is non-null. If the right is null, it writes the false marker and does not call WriteMachSendRight(); this is a valid serialized null handle, not an automatic serialization failure. On read, false produces a null UniqueMachSendRight and returns true. A true marker requires ConsumeMachSendRight(), and a missing transmitted right makes Read() fail.

The Reynard IOSurfacePort ParamTraits specialization calls WriteParam(writer, std::move(param.mPort)) and ReadParam(reader, &result->mPort). This transfers the owned send right into IPC; it does not call RetainMachSendRight(). The earlier statement in section 1 that this serialization path calls RetainMachSendRight() was incorrect and is superseded by this section. RetainMachSendRight() exists as a separate helper used by other subsystems when they explicitly need another send-right reference; no use of it was found in the inspected IOSurfacePort implementation.

Consequently, if IOSurfaceCreateMachPort() returns MACH_PORT_NULL, the descriptor can still be serialized with a null port. The receiver's GetSurface() will fail to import that null port and then the receiver patch attempts numeric surfaceId lookup. This confirms that the sender currently has no explicit validity gate and that a null port is not surfaced as an IPC serialization error.

## 11. Platform reachability of remaining numeric-ID consumers

The inspected GLBlitHelper MacIOSurface descriptor branch is guarded by XP_MACOSX. The VRManager and OpenVR MacIOSurface code paths are likewise guarded by XP_MACOSX. These are macOS-only consumers in this source configuration and are not part of the iOS XP_IOS TextureHost dispatch path. They should retain their existing same-process/platform assumptions unless a separate macOS change is intended.

WebGPU remains different: dom/webgpu/moz.build explicitly builds SharedTextureMacIOSurface.cpp for both cocoa and uikit. Its old descriptor constructor call therefore remains relevant to the iOS source set and must be updated when the descriptor schema gains IOSurfacePort.

## 12. Revised IPC findings

- Empty UniqueMachSendRight serialization: valid null marker is written; not an automatic IPC serialization failure.
- Valid UniqueMachSendRight serialization: ownership is moved into the IPC message; no retain operation occurs in IOSurfacePort::ParamTraits.
- Missing right after a true marker: receiver Read() fails.
- IOSurfaceCreateMachPort() returning null: currently not checked by IOSurfacePort::FromSurface() or the two producer patches inspected.
- Numeric-ID fallback after null/failed port import: confirmed by the receiver patch.
- GLBlitHelper / VR numeric-ID consumer relevance to iOS: excluded by XP_MACOSX guards in the inspected source.
- WebGPU constructor mismatch: remains in the iOS build source set.

## Status

- Creation/serialization gap identified: yes.
- Port-aware TextureClient and SharedSurface producers confirmed: yes.
- WebGPU producer constructor mismatch identified: yes (source-level compile blocker; not compiler-run verified).
- Numeric-ID fallback confirmed: yes.
- VideoToolbox planar versus bi-planar output distinction confirmed: yes.
- Existing CPU helpers proven to cover native NV12/P010 fallback: no.
- Complete Mach/IOSurface/WebRender release proof: no.
- GLBlitHelper and VR numeric-ID consumers: XP_MACOSX-only; not part of iOS path.
- Source fix committed: no.
- Compile/device/thermal validation: not performed.

## 13. UIKit TextureHost dispatch and WebRender import audit (2026-12-10)

This section inspects the pinned Gecko revision directly, including `gfx/layers/opengl/TextureHostOGL.cpp`, `gfx/layers/composite/TextureHost.cpp`, `gfx/layers/moz.build`, `gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp`, `gfx/webrender_bindings/moz.build`, `gfx/2d/MacIOSurface.cpp`, and `gfx/gl/GLContextEAGL.h`.

### 13.1 Build inclusion is not runtime dispatch

The build files include these files for both `cocoa` and `uikit`:

- `gfx/layers/opengl/MacIOSurfaceTextureClientOGL.cpp`
- `gfx/layers/opengl/MacIOSurfaceTextureHostOGL.cpp`
- `gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp`

This only proves those translation units are in the source set. It does not prove the UIKit compositor can construct or use the host.

In `TextureHostOGL.cpp`, both the MacIOSurface header include and the `TSurfaceDescriptorMacIOSurface` factory case are guarded by `#ifdef XP_MACOSX`. On UIKit, the factory switch has no MacIOSurface case and reaches its unsupported-type default path.

In `TextureHost.cpp`, the top-level `TextureHost::Create()` switch does contain an unguarded MacIOSurface descriptor case and forwards it to `CreateTextureHostOGL()`. Thus the iOS call reaches the OGL factory but that factory does not construct a host. This is a concrete dispatch gap, not merely a missing source file.

### 13.2 The WebRender host contains an EAGL-shaped path, but its GL import is not implemented for iOS

`RenderMacIOSurfaceTextureHost.cpp` is compiled for UIKit. It conditionally includes `GLContextEAGL.h` outside `XP_MACOSX`, asserts an EAGL context in its lock path, and uses the context's preferred MacIOSurface texture target.

`GLContextEAGL::GetPreferredMacIOSurfaceTextureTarget()` returns `GL_TEXTURE_2D`, which is the correct target family for OpenGL ES; it is not proof that an IOSurface can actually be bound to that texture.

The decisive limitation is in `MacIOSurface::BindTexImage()`: the implementation containing the CGL and EGL IOSurface client-buffer import cases is inside `#ifdef XP_MACOSX`. The non-macOS branch ends in `MOZ_CRASH("unimplemented")`. UIKit/EAGL therefore has no working implementation in this pinned source for the call made by `RenderMacIOSurfaceTextureHost::Lock()` -> `CreateTextureForPlane()` -> `MacIOSurface::BindTexImage()`.

Consequently, simply widening the TextureHost factory guard to include UIKit would not make the hardware WebRender import path safe. It could create a host that later enters an explicitly unimplemented BindTexImage path and crashes.

### 13.3 A separate SWGL CPU-map route exists, but is not yet proven as a complete iOS solution

`RenderMacIOSurfaceTextureHost` derives from `RenderTextureHostSWGL` and implements `MapPlane()` / `UnmapPlanes()` by locking the IOSurface and exposing plane base addresses and row strides. This is a distinct CPU-mapped SWGL route; it does not call `BindTexImage()` in those methods.

This is useful evidence that a software-rendering import path was designed into the shared host class. It does not establish that the iOS build selects SWGL for this descriptor, that all relevant pixel formats are accepted by SWGL, or that the frame synchronization/fence protocol is correct for iOS. Those points need explicit call-path and runtime capability verification before enabling the UIKit dispatch.

### 13.4 Required design decision

Do not solve this by changing only `#ifdef XP_MACOSX` to a broad `XP_DARWIN` or UIKit condition.

The next implementation must choose and validate one of these explicit strategies:

1. **Native EAGL IOSurface importer:** implement a real iOS API path for importing each supported IOSurface plane into GL textures, with format/extension checks, failure handling, texture lifetime, and iOS 15/16 device coverage. The existing EAGL texture target selection is not the importer.
2. **SWGL-only IOSurface path:** prove that the iOS compositor selects the SWGL MapPlane route for these images, validate all required NV12/P010/RGB layouts and color metadata, and ensure locking/fence synchronization and frame retention are correct. Do not expose the descriptor to an EAGL Lock path that calls the unimplemented BindTexImage.
3. **Safe rejection / alternate frame path:** until one of the above is complete, reject unsupported UIKit IOSurface descriptors cleanly and route video through an independently validated copy/software path. Do not silently claim the Mach-port change alone enables iOS zero-copy video.

### 13.5 Status update

- UIKit source inclusion for MacIOSurface TextureHost and WebRender host: confirmed.
- UIKit runtime TextureHost factory case: absent.
- Top-level descriptor dispatch to OGL factory: present, but factory cannot create the UIKit host.
- EAGL preferred texture target: GL_TEXTURE_2D.
- UIKit/EAGL implementation of MacIOSurface::BindTexImage: absent; non-macOS branch crashes as unimplemented.
- WebRender SWGL MapPlane implementation: present, but iOS selection, supported formats, and synchronization are not yet proven.
- Safe to widen the factory guard alone: no.
- Native iOS IOSurface importer / verified SWGL-only path: not implemented or validated.
- Compile, IPA/TIPA, and device validation: not performed.


### 13.6 Existing iOS-native CoreAnimation video route worth evaluating

The pinned `gfx/layers/NativeLayerCA.mm` is compiled for both `cocoa` and `uikit`. Its `NativeLayerCARepresentation::EnqueueSurface()` converts an IOSurface reference to a CVPixelBuffer with `CVPixelBufferCreateWithIOSurface()`, creates a `CMVideoFormatDescription`, and enqueues a sample to an `AVSampleBufferDisplayLayer`. The code includes iOS 14 availability handling for `requiresFlushToResumeDecoding`.

This proves Gecko already has an iOS-capable IOSurface -> CVPixelBuffer -> CoreMedia/AVSampleBufferDisplayLayer path for specialized native video presentation. It is a promising alternative to implementing a general EAGL IOSurface texture importer for video frames.

It does not prove that the Reynard iOS build selects this specialized-video route for ordinary web video, that its layer is enabled for the relevant content, or that it covers non-video IOSurface textures. Before choosing it, audit the `mSpecializeVideo` selection and NativeLayerCA activation path under UIKit, then verify frame timing, color/HDR metadata, fence handling, layer teardown, and fallback behavior. Keep this separate from the general WebRender texture-host path.


### 13.7 Native video specialization selection is conditional, not a universal fallback

The pinned `NativeLayerCA::ShouldSpecializeVideo()` logic only considers YUV/video surfaces. It returns true for DRM or HDR video; for ordinary SDR video it requires the `gfx.core-animation.specialize-video` preference and a fullscreen root window. The specialized display layer is therefore conditional and cannot be treated as the default route for every webpage video or livestream.

The file's `NativeLayerCARepresentation::EnqueueSurface()` path is real and converts IOSurface -> CVPixelBuffer -> CMVideoFormatDescription -> CMSampleBuffer -> AVSampleBufferDisplayLayer. But the current selection policy and compositor activation still need UIKit-specific validation. In particular, do not change the fullscreen/pref policy or force specialization globally as a shortcut: that could alter compositing, overlays, clipping, and power behavior.

Next audit target: trace where the UIKit compositor creates NativeLayerCA instances and how a WebRender external image is attached to them. Determine whether iOS 15/16 uses this route for normal SDR video, only DRM/HDR, or not at all under the Reynard build configuration.


### 13.8 UIKit window does create a NativeLayerRootCA; ordinary surfaces can be presented as CALayer contents

The pinned `widget/uikit/nsWindow.mm` creates `NativeLayerRootCA::CreateForCALayer([mNativeView rootCALayer])` during window creation, sets its backing scale, and returns it from `nsWindow::GetNativeLayerRoot()`. This confirms that the UIKit widget exposes a real CoreAnimation native-layer root; the native-layer code is not merely compiled but is wired into the iOS window.

`NativeLayerRootCA::CreateLayer()` constructs `NativeLayerCA`. When `NativeLayerCARepresentation::ApplyChanges()` receives a front IOSurface and `aSpecializeVideo == false`, it assigns the IOSurface directly to `mContentCALayer.contents`. This is distinct from the EAGL/WebRender GL texture path and does not call `MacIOSurface::BindTexImage()`.

For specialized video, the same layer instead uses `AVSampleBufferDisplayLayer` and `EnqueueSurface()` (IOSurface -> CVPixelBuffer -> CMSampleBuffer). The ordinary CALayer contents route is therefore a plausible UIKit-native presentation route for regular video surfaces, while the specialized route is conditional.

This substantially narrows the next question: the iOS widget has a native-layer root and NativeLayerCA has IOSurface presentation code. The remaining proof is whether the actual iOS compositor promotes the relevant video external images into NativeLayerCA, under what conditions, and whether its synchronization/retention logic is correct. Do not implement a general EAGL importer before tracing this existing native-layer route; it may already be the intended efficient iOS presentation mechanism for promoted video layers.


### 13.9 The pre-attach Lock also performs producer-fence synchronization

A further check shows that `RenderCompositorNativeOGL::AttachExternalImage()` calling `image->Lock()` is not merely creating a GL texture unnecessarily. `RenderMacIOSurfaceTextureHost::Lock()` obtains the producer write fence from `CompositeProcessFencesHolderMap` and calls `writeFence->ServerWait(mGL, TimeDuration::FromMilliseconds(10000))` before returning the external image. The return value is currently ignored.

The native compositor later calls `NativeLayerCA::GetGpuFence()` while adding the external surface and stores that fence in `mPendingGpuFences`; `RenderCompositorNativeOGL::WaitForGPU()` client-waits on prior-frame fences. These are distinct directions of synchronization:
- producer write fence -> compositor/native layer must not read an unfinished frame;
- compositor read/use fence -> producer must not recycle the IOSurface while it is still in use.

Therefore, removing the pre-attach `Lock()` without replacing the producer-write wait would risk a read-before-write race. Retaining the current Lock is also unsafe on UIKit because its GL import reaches the unimplemented `BindTexImage()` path.

`GpuFenceMTLSharedEvent::ServerWait()` only inserts a server-side EGL wait when the context is `GLContextType::EGL` and the required ANGLE extensions exist. For an EAGL context it falls back to `ClientWait()`, which polls the shared event with 1 ms sleeps until signaled or timeout. This means an iOS path using this fence type can block the render thread waiting for the producer; it is not an EAGL GPU-queue wait.

Any native-layer bypass must preserve both synchronization directions and define failure behavior. A safe design likely needs a distinct native-layer preparation operation that:
1. obtains and validates the producer write fence;
2. waits or imports that fence using a synchronization primitive supported by the actual iOS compositor/Metal path;
3. returns failure on timeout instead of continuing to display an unsynchronized frame;
4. attaches the IOSurface to NativeLayerCA without creating an EAGL texture;
5. keeps the existing consumer/read-fence retention until the native layer has finished using the surface.

Do not simply skip `Lock()`, ignore the fence, or move a potentially long CPU wait onto an unbounded hot path. The producer/consumer fence ordering must be designed before implementing the bypass.


### 13.10 Ordinary WebRender external-image sampling confirms the hardware crash path

The pinned `RendererOGL.cpp` external-image handler performs this sequence:

1. Looks up the `RenderTextureHost`.
2. Calls `GetCompositor()->MaybeWaitingForPendingReadFence(texture)`.
3. If a GL context exists, calls `texture->Lock(aChannelIndex, gl)`.
4. Only when there is no GL context and an SWGL context exists does it call `texture->LockSWGL(...)`.

The pinned `RenderCompositor::Create()` selects `RenderCompositorNativeSWGL` for the XP_DARWIN software-WebRender branch, but selects `RenderCompositorNativeOGL` for the XP_DARWIN hardware-WebRender branch. Therefore the iOS hardware-WebRender path reaches `RenderMacIOSurfaceTextureHost::Lock()`, which calls `MacIOSurface::BindTexImage()` and reaches the non-macOS `MOZ_CRASH("unimplemented")` branch. This is not limited to the optional native compositor's `AttachExternalImage()` callback; it is also the ordinary external-image sampling route.

The SWGL route is structurally different: `RenderMacIOSurfaceTextureHost` inherits `RenderTextureHostSWGL` and supplies `MapPlane()` / `UnmapPlanes()`, so SWGL can read the IOSurface's CPU-mapped planes without calling BindTexImage. However, this is a software path and its iOS video format correctness, memory bandwidth, thermal impact, and fence behavior remain unverified. It should not be selected as a blanket fix for a low-heat browser without measurements.

### 13.11 Revised platform path matrix

| iOS/WebRender path | External image operation | Current assessment |
|---|---|---|
| Hardware WebRender (GL/EAGL) | `RenderMacIOSurfaceTextureHost::Lock()` -> `BindTexImage()` | Not implemented on UIKit; crashes in pinned source. |
| Software WebRender (SWGL) | `LockSWGL()` -> `MapPlane()` / `UnmapPlanes()` | CPU-map path exists; format, synchronization, and performance validation outstanding. |
| Native CoreAnimation external surface | `NativeLayerCA::AttachExternalImage()` consumes the RenderMacIOSurfaceTextureHost | UIKit root exists; native presentation is viable in principle, but native compositor setup currently performs a preceding `Lock()` and the producer fence wait must be preserved if that lock is bypassed. |
| Native specialized video | `AVSampleBufferDisplayLayer` via `CVPixelBufferCreateWithIOSurface()` | iOS-capable source path exists, but activation is conditional (DRM/HDR, or pref + fullscreen for ordinary SDR). |

This matrix rules out a guard-only fix. A correct implementation must deliberately choose the iOS hardware importer, a validated SWGL route, or a native-layer presentation route with explicit producer-fence synchronization and a clean fallback.


### 13.12 Existing Wayland direct-composition bypass provides a concrete implementation pattern

The pinned `RendererOGL.cpp` already has a platform-specific optimization for directly composited Wayland DMABUF images. When `aIsComposited` is true and the compositor type is WAYLAND, it calls `texture->Lock(aChannelIndex, nullptr)` instead of passing a GL context.

`RenderDMABUFTextureHost::Lock()` treats a null GL context as the direct-composition path and returns a zero texture handle with the correct image dimensions. Its comment explicitly says the Wayland compositor attaches the DMABUF as-is and never samples it, so this avoids per-frame EGLImage import and BO mapping.

There is a close structural analogue on Darwin: `RenderCompositorNative::AttachExternalImage()` attaches the RenderTextureHost to a NativeLayer, and `NativeLayerCA::AttachExternalImage()` consumes the IOSurface from `RenderMacIOSurfaceTextureHost` directly. The existing renderer callback already receives `aIsComposited`, and the compositor reports `CORE_ANIMATION` when `UseWebRenderCompositor()` is enabled.

This suggests a narrowly scoped candidate (not yet implemented): for `aIsComposited && CompositorType()==CORE_ANIMATION && texture->AsRenderMacIOSurfaceTextureHost()`, use a dedicated null-GL/native-layer lock path instead of the ordinary EAGL texture lock. That path must return a zero texture handle with the proper dimensions, wait for the producer write fence using a supported bounded wait, and return an invalid image on timeout/failure. It must leave the IOSurface and consumer fence ownership intact for NativeLayerCA.

Do not copy the DMABUF implementation literally: DMABUF's current null-context lock has no equivalent IOSurface producer-fence wait. The MacIOSurface route has an explicit MTLSharedEvent write fence and must preserve it. Also do not apply this bypass when `aIsComposited` is false or the compositor type is DRAW; those cases still need a real EAGL importer or a validated SWGL path.

This candidate is materially safer and smaller than implementing a general CVPixelBuffer-to-EAGL texture cache path, but it depends on the UIKit native compositor actually being enabled for the target configuration. That runtime/configuration question is the next audit item.


### 13.13 UIKit compositor selection and native-compositor feature gate

The pinned RenderCompositor::Create() has separate XP_DARWIN selection logic:

- With software WebRender, a non-headless Darwin widget selects RenderCompositorNativeSWGL.
- With hardware WebRender, it attempts RenderCompositorLayerNativeOGL only when gfxVars::UseWebRenderCompositor() and CompositorOptions::AllowNativeCompositor() are both true and the layer-compositor preference is enabled.
- Otherwise, the Darwin hardware path still selects RenderCompositorNativeOGL.

The last point is important: the class name RenderCompositorNativeOGL does not mean native external-video composition is active. It can use NativeLayerCA for the window's main output while operating in ordinary DRAW compositor mode.

CompositorOptions::mAllowNativeCompositor defaults to true. nsIWidget::CreateCompositorOptions() sets it from WidgetTypeSupportsNativeCompositing(). The base nsIWidget implementation returns true, and the UIKit nsWindow class does not override it in the inspected source. Thus UIKit does not reject the native compositor at the widget-capability layer.

The actual feature gate is gfxVars::UseWebRenderCompositor():

- gfxConfigManager::ConfigureWebRender() initializes Feature::WEBRENDER_COMPOSITOR with SetDefaultFromPref("gfx.webrender.compositor", true, false, ...); the default is false.
- gfx.webrender.compositor.force-enabled also defaults to false.
- gfxPlatform sets UseWebRenderCompositor only when the feature is enabled.
- RenderCompositorNative::CompositorType() returns CORE_ANIMATION only when this variable is true; otherwise it returns DRAW.
- RenderCompositorNative::ShouldUseNativeCompositor() returns the same feature variable, and CreateExternalSurface() asserts that native composition is enabled.

Therefore the existence of NativeLayerRootCA and the selection of RenderCompositorNativeOGL do not prove that external IOSurface video layers are being promoted into CoreAnimation. Under Gecko's default compositor preference, native external-surface composition is off unless the application/profile explicitly enables it or a force-enable configuration is applied.

The UIKit GfxInfo::GetFeatureStatusImpl() explicitly treats OpenGL layers and WebGL OpenGL as supported, then delegates other feature statuses to GfxInfoBase. It contains no separate iOS-specific allow rule for FEATURE_WEBRENDER_COMPOSITOR. The exact Reynard runtime preference/profile state still needs to be checked before concluding which mode its packaged app actually selects.

### 13.14 What the WebRender aIsComposited flag actually means

In the pinned Rust WebRender source, CompositorSurfaceKind::Blit maps to is_composited() == false; only Underlay and Overlay map to true. The value is passed through ExternalImageHandler::lock() to RendererOGL::wr_renderer_lock_external_image().

The existing null-GL bypass in that function is still Wayland-only and DMABUF-only. Darwin MacIOSurface images do not use it. Without a new iOS/CoreAnimation-specific branch, a GL-backed renderer still calls RenderMacIOSurfaceTextureHost::Lock(channel, gl).

The native external-surface route is separately gated: WebRender only creates a native external surface when the compositor kind uses native tiles; Gecko's RenderCompositorNative::CreateExternalSurface() also asserts ShouldUseNativeCompositor(). Once such a surface exists, the external image is attached to a NativeLayerCA, which can consume the IOSurface directly.

This does not cover every video frame. The YUV promotion logic in the pinned tile_cache/mod.rs only considers YUV primitives carrying PrimitiveFlags::PREFER_COMPOSITOR_SURFACE. For 8-bit YUV, when the YUV overlay stability option is enabled, the primitive must keep the same picture-space coverage rectangle for 15 consecutive frames before promotion is allowed. Wide-color/HDR YUV skips that stability delay, but promotion still has to pass the compositor's other restrictions.

Promotion then tries Overlay and Underlay strategies and can be rejected for reasons including complex masks/clips, non-root tile caches, backdrop-filter intersections, overlay/underlay overlap, surface-count limits, and low-quality pinch zoom. A native external surface is created only if the compositor kind supports native tiles. If the primitive is not promoted, it remains a Blit and its external image lock receives aIsComposited == false.

Consequently, a CoreAnimation null-GL bypass keyed on aIsComposited == true would protect only the subset of YUV/video frames actually promoted to native compositor surfaces. It would not fix the ordinary Blit path, which still needs a working EAGL importer or a validated alternate path.

### 13.15 Specialized AVSampleBuffer video is not enabled by default on UIKit

The pinned StaticPrefList.yaml declares gfx.core-animation.specialize-video true only under MOZ_AARCH64 && XP_MACOSX; the #else default is false. An iOS/UIKit build is not XP_MACOSX, even when its CPU is AArch64, so the default preference is false on iOS.

The previously audited ShouldSpecializeVideo() logic still allows DRM and HDR video to use the specialized layer. Ordinary SDR video requires the preference and a fullscreen root window. Thus the existing CVPixelBufferCreateWithIOSurface() -> CoreMedia -> AVSampleBufferDisplayLayer path cannot be treated as the default iOS SDR-video route.

### 13.16 Updated design decision and remaining proof

The Wayland-style direct-composition bypass remains a plausible narrow optimization for a video surface that WebRender has already promoted to a native CoreAnimation external surface. It is not a general repair for the iOS hardware WebRender path:

1. Gecko's native-compositor feature defaults off; the Reynard app's actual pref/profile override has not yet been inspected.
2. Even when enabled, only promoted Underlay/Overlay YUV surfaces receive aIsComposited == true; Blit video continues through ordinary external-image sampling.
3. The pre-attach producer-write fence wait must be replaced with a bounded, iOS-supported synchronization operation before bypassing Lock().
4. The consumer/read-fence lifetime and IOSurface retention must remain intact.
5. Ordinary SDR specialized AVSampleBuffer presentation is also off by default on UIKit.

Do not implement the direct-composition bypass as the sole iOS fix. The next audit must inspect Reynard's shipped preference/profile configuration, establish whether its iOS target selects hardware or software WebRender, and trace where the iOS VideoToolbox output is marked PREFER_COMPOSITOR_SURFACE. Then the implementation can be split into (a) a safe promoted-native-surface fast path and (b) a complete supported path for non-promoted Blit frames. No Gecko runtime patch or compile should begin until this coverage gap is resolved.


## 14. Producer-write fence, native-layer retention, and missing consumer-release proof

This section checks the pinned Gecko revision `33d569888c777e03a147c8318550602589eca55d` directly in `RenderMacIOSurfaceTextureHost.cpp`, `RendererOGL.cpp`, `RenderCompositorNative.cpp/.h`, and `NativeLayerCA.mm/.h`.

### 14.1 The existing EAGL Lock sequence waits too late and ignores failure

The pinned `RenderMacIOSurfaceTextureHost::Lock()` performs these operations in this order:

1. Selects or switches the GL context and makes it current.
2. Creates the per-plane GL texture handles.
3. Calls `CreateTextureForPlane()`, which invokes `MacIOSurface::BindTexImage()`.
4. Only after the texture import does it call `GetGpuFence()` and `writeFence->ServerWait(..., 10000ms)`.
5. It ignores the boolean result of `ServerWait()` and returns a valid external-image handle.

This confirms two implementation defects relevant to a native-layer bypass:
- The producer-write wait is currently after the GL import, not before the IOSurface is exposed to the consumer.
- A failed or timed-out wait does not invalidate the external image; the function continues as if synchronization succeeded.

A direct CoreAnimation path must move producer synchronization into a preparation stage that completes before attaching the IOSurface, and it must propagate timeout/failure as an invalid frame. It must not reuse the existing GL Lock unchanged.

### 14.2 Lock(nullptr) is not a safe iOS equivalent of the Wayland path

The current `RenderMacIOSurfaceTextureHost::Lock()` assumes a usable GL context: it calls `mGL->MakeCurrent()` when the context changes, checks `!mGL` as a failure, and later uses the GL context to create/import textures. Passing a null context is therefore not a supported direct-presentation mode. Depending on the prior context state, the context-switch branch can dereference the null context; otherwise the method returns an invalid image.

The Wayland optimization is implemented in the renderer callback by selecting a null-context lock only for DMABUF. It is not a generic contract that every RenderTextureHost can be locked with a null GL context.

**Implementation constraint:** add a dedicated IOSurface/native-layer preparation API or an explicit native-lock mode. Do not copy the Wayland call `Lock(channel, nullptr)` for MacIOSurface.

### 14.3 The fence collected by NativeLayerCA remains the producer-write fence

The call chain is explicit:

- `RenderMacIOSurfaceTextureHost::GetGpuFence()` obtains `CompositeProcessFencesHolderMap::GetWriteFence(...)`.
- `NativeLayerCA::GetGpuFence()` delegates directly to that method.
- `RenderCompositorNative::AddSurface()` collects the returned fence for external surfaces into `mPendingGpuFences` when the WebRender backend is hardware.
- `RenderCompositorNativeOGL::InsertFrameDoneSync()` moves those fences into `BackPressureFences` and inserts a GL sync.
- `RenderCompositorNativeOGL::WaitForGPU()` client-waits on the previous frame's stored fences and GL sync.

This is not a consumer read/release fence returned to the decoder. The stored IOSurface fence is the producer-write fence. The GL sync records completion of compositor GL commands; it does not, by itself, prove that CoreAnimation or the display server has finished reading an externally attached IOSurface.

The `WaitForGPU()` path uses `ClientWait(TimeDuration::Forever())` for these stored fences. That is an unbounded wait, and it is not the bounded producer-wait/failure contract required by the proposed native bypass.

### 14.4 NativeLayerCA retains a host reference, but that is not a read-completion signal

`NativeLayerCA::AttachExternalImage()` stores the incoming `RenderMacIOSurfaceTextureHost` in its `RefPtr mTextureHost`. The layer therefore retains the host object while that host remains attached. A subsequent attachment replaces that reference; layer destruction also releases it.

This is useful ownership protection, but it does not prove that the platform compositor has completed its read of the previous IOSurface at the moment the reference is replaced. The underlying CALayer/AVSampleBuffer presentation objects have their own retention behavior, and the inspected code does not expose a per-frame consumer-release fence from those objects back to the decoder.

Likewise, `RenderCompositorNative::WaitUntilPresentationFlushed()` waits for the native-layer root's commit processing. A processed CoreAnimation transaction is not, by itself, proof that the display pipeline has finished consuming every submitted video surface.

### 14.5 No explicit native-compositor read-fence implementation was found in this path

`RendererOGL::wr_renderer_lock_external_image()` calls `MaybeWaitingForPendingReadFence(texture)` before locking an external image. In the pinned `RenderCompositor` base class, that method is a no-op and `GetAndResetReadFence()` returns null by default. The inspected `RenderCompositorNativeOGL` implementation does not override either method.

Therefore the NativeOGL/CoreAnimation route audited here does not provide an explicit read-fence handoff through those interfaces. This is separate from the producer-write fence obtained through `CompositeProcessFencesHolderMap`.

### 14.6 Revised synchronization requirements before a direct-attach implementation

The native bypass must not be implemented until the following are designed and source-verified:

1. **Producer readiness:** acquire the exact producer-write fence for the frame; perform a bounded wait or supported native synchronization import before attaching the IOSurface; reject the frame on missing/failed synchronization according to an explicit policy.
2. **Consumer ownership:** retain a frame-specific IOSurface/host reference for as long as CoreAnimation may read it. Do not infer completion from decoder output replacement, host-ref replacement, GL command completion, or transaction submission alone.
3. **Consumer release:** identify a real completion/release signal for the UIKit presentation path, or use a conservative bounded in-flight retention policy with a documented upper bound and back-pressure. Do not label the existing `mPendingGpuFences` as a read fence.
4. **Failure and teardown:** cover timeout, compositor pause/resume, layer replacement, tab/window destruction, and process shutdown without early reuse or indefinite retention.
5. **Path coverage:** keep the direct-attach optimization limited to genuinely promoted native external surfaces. Non-promoted Blit frames still require a separately valid EAGL importer or a verified alternate path.

### 14.7 Status

- Producer fence source is `GetWriteFence()`: confirmed.
- Existing EAGL Lock waits after texture import: confirmed.
- Existing EAGL Lock ignores the `ServerWait()` result: confirmed.
- Existing MacIOSurface Lock supports a null-GL direct path: no; explicitly unsupported by its implementation.
- NativeLayerCA retains a `RenderMacIOSurfaceTextureHost` reference while attached: confirmed.
- `mPendingGpuFences` is a consumer read-fence channel: no.
- NativeOGL `MaybeWaitingForPendingReadFence()` / `GetAndResetReadFence()` provide a read-release protocol: no; base defaults remain in effect.
- Exact CoreAnimation consumer completion signal for UIKit video frames: not established.
- Safe producer reuse point after native presentation: not established.
- Runtime source changes, compile, IPA/TIPA, and device validation: not performed.

**Decision:** the Wayland-style bypass remains a viable optimization candidate only after both producer readiness and consumer-release ownership are solved. The current source does not yet justify skipping Lock() and releasing/recycling frames on the existing GL/back-pressure path.


## 15. CoreAnimation's actual IOSurface retention and the absence of a per-frame release callback

The pinned `gfx/layers/NativeLayerCA.mm` was inspected around `NativeLayerCA::ApplyChanges()`, `NativeLayerCARepresentation::ApplyChanges()`, and `NativeLayerCARepresentation::EnqueueSurface()`.

### 15.1 Ordinary native-layer presentation assigns the IOSurface to CALayer contents

For a non-specialized layer, `NativeLayerCARepresentation::ApplyChanges()` assigns the incoming IOSurface directly to `mContentCALayer.contents`. The layer representation therefore owns the current contents object through CoreAnimation's layer property. This is the direct IOSurface presentation route identified in the previous audit.

However, the inspected Gecko code does not receive a callback from CALayer saying that the render server/display pipeline has finished reading a particular previous contents IOSurface. Replacing `contents` is not itself a documented per-frame release acknowledgement in this code.

### 15.2 Specialized video wraps IOSurface in a retained CoreVideo/CoreMedia sample chain

For specialized video, `EnqueueSurface()`:

1. Calls `CVPixelBufferCreateWithIOSurface()` for the IOSurface.
2. Creates a `CMVideoFormatDescription` from the pixel buffer.
3. Creates a ready `CMSampleBuffer` using that pixel buffer and format description.
4. Calls `[videoLayer enqueueSampleBuffer:sampleBuffer]`.
5. Returns, allowing the local RAII wrappers for the pixel buffer, format description, and sample buffer to release their local ownership.

The queued sample buffer retains the image-buffer dependency while it is owned/used by the AVSampleBufferDisplayLayer. But this function does not attach a completion handler or return a per-frame release token to Gecko. The layer's `readyForMoreMediaData` property is only logged when false; the current code still proceeds to enqueue the sample.

Thus the sample-buffer route demonstrates native ownership transfer into CoreMedia/AVFoundation, not a Gecko-visible signal that a particular IOSurface is now safe for decoder reuse.

### 15.3 What this proves—and what it does not

- Ordinary CALayer path: direct IOSurface assignment is confirmed.
- Specialized path: IOSurface -> CVPixelBuffer -> CMSampleBuffer -> AVSampleBufferDisplayLayer enqueue is confirmed.
- The local CoreVideo/CoreMedia objects are RAII-released after enqueue: confirmed.
- A per-frame CoreAnimation/AVSampleBuffer completion callback that Gecko can use as a decoder release fence: not found in the inspected implementation.
- `readyForMoreMediaData == false` causes a hard rejection/back-pressure wait: no; it currently produces a diagnostic log and enqueue continues.
- Replacing CALayer contents or enqueueing a later sample proves the previous IOSurface is no longer in use: not established.

### 15.4 Design consequence

Do not release the decoder's last frame reference merely because `AttachExternalImage()`, `ApplyChanges()`, `CommitToScreen()`, or `enqueueSampleBuffer()` returned. A safe design must either identify a platform-supported completion mechanism that can be tied to each submitted frame, or retain each frame independently until a conservative and validated release condition is met. Any bounded-retention strategy must include explicit back-pressure and a safe fallback when the bound is reached; it must not silently recycle an in-flight surface.

### 15.5 Status

- Native CALayer direct IOSurface assignment: confirmed.
- AVSampleBufferDisplayLayer IOSurface wrapping/enqueue path: confirmed.
- Gecko-visible per-frame consumer completion/release event: not found.
- AVSampleBufferDisplayLayer readiness enforced as back-pressure in current code: no.
- Safe early IOSurface reuse based solely on a later frame/transaction: not proven.
- Runtime code changes, compile, IPA/TIPA, and device validation: not performed.


## 16. Public Apple API audit: release signals versus queue back-pressure (2026-12-10)

This section evaluates the public Apple API candidates that might appear to expose an IOSurface consumer-release signal. The goal is deliberately narrow: determine whether any API can safely tell Gecko that one specific IOSurface frame has finished being consumed by CoreAnimation/AVFoundation and may be returned to VideoToolbox for reuse.

### 16.1 IOSurface use-count APIs are not frame-completion fences

Apple documents:

- `IOSurfaceGetUseCount()` as returning the per-process usage count for an IOSurface.
- `IOSurfaceIsInUse()` as returning whether an IOSurface is in use by any process in the system.

These are usage-state queries, not documented producer/consumer synchronization primitives. The per-process use count does not report the display server's completion state. The system-wide boolean has no frame submission identifier, consumer identity, completion callback, or documented ordering guarantee that would make a sampled `false` value equivalent to a GPU/display read fence. It is therefore not safe to treat either API as the decoder's per-frame release signal.

References:
- https://developer.apple.com/documentation/iosurface/iosurfacegetusecount%28_%3A%29
- https://developer.apple.com/documentation/iosurface/iosurfaceisinuse%28_%3A%29

### 16.2 CATransaction completion is not a CALayer contents-consumed callback

Apple documents `CATransaction` as grouping layer-tree operations into atomic updates to the render tree. Its completion block is guaranteed when animations added by the transaction group have completed or been removed; when no animations are added, the block can run immediately.

That callback is not documented as a signal that the render server or display hardware has finished reading a particular `CALayer.contents` IOSurface. It carries no per-content frame token and cannot be used as a decoder release fence. A transaction commit/completion can therefore be useful for layer-tree sequencing, but not for proving that an external IOSurface is no longer being scanned out or sampled.

References:
- https://developer.apple.com/documentation/quartzcore/catransaction
- https://developer.apple.com/documentation/quartzcore/kcatransactioncompletionblock

### 16.3 AVSampleBufferDisplayLayer readiness is queue back-pressure, not per-sample release

Apple's documentation describes `readyForMoreMediaData` / `isReadyForMoreMediaData` as the layer's ability to accept more sample buffers and as an indication of internal queue occupancy. The value may change asynchronously as previously supplied samples are decoded and displayed. Apple advises clients to hold back input when the property is false and to avoid unbounded enqueueing.

The newer sample-buffer receiver API provides asynchronous enqueueing and a readiness-driven supply model. This is a better input-pacing mechanism than blindly enqueueing every frame, but the documented contract still concerns when the renderer can accept more samples. It does not return a completion token for a particular sample or document that a particular source IOSurface is safe to recycle as soon as enqueue suspends/resumes or the renderer becomes ready again.

References:
- https://developer.apple.com/documentation/avfoundation/avsamplebufferdisplaylayer/isreadyformoremediadata
- https://developer.apple.com/documentation/avfoundation/avsamplebufferdisplaylayer/requestmediadatawhenready%28on%3Ausing%3A%29
- https://developer.apple.com/documentation/avfoundation/avsamplebufferrendersynchronizer/samplebufferreceiver%28adding%3A%29-rxap

### 16.4 Updated conclusion and implementation direction

No public API examined in this pass provides a documented, frame-specific CoreAnimation/AVSampleBuffer consumer-release fence that Gecko can directly hand back to VideoToolbox.

The APIs do provide useful but weaker primitives:
- IOSurface use-state inspection, without a documented frame-specific release guarantee.
- Core Animation transaction/animation completion, without display-consumption semantics.
- AVFoundation queue readiness and asynchronous input pacing, without per-sample source-buffer release acknowledgement.

Therefore the direct IOSurface native-layer bypass remains blocked for decoder-surface recycling. Do not implement polling of `IOSurfaceIsInUse()`, CATransaction completion, or AVSampleBuffer readiness as a substitute read fence.

A future safe design must use one of:
1. A documented platform/driver synchronization primitive that is tied to the actual consumer read and can be associated with the exact IOSurface frame.
2. An ownership model in which Gecko keeps independent references to each submitted frame and only recycles through a proven producer/decoder pool contract; queue readiness may provide back-pressure but cannot alone release a particular in-flight frame.
3. A conservative fallback that avoids direct decoder-surface reuse (for example, copies into compositor-owned surfaces) until a true release contract is available. Any bounded queue must stop accepting new frames or switch paths at its limit; it must never silently recycle a still-owned surface.

This is a public-API documentation audit, not runtime instrumentation. It does not prove undocumented internal behavior, and it does not claim that no private Apple mechanism exists. No Gecko runtime code was changed, no compile was run, and no IPA/TIPA or device test was performed.

### 16.5 Status

- `IOSurfaceGetUseCount()` documented as per-process usage count: confirmed.
- `IOSurfaceIsInUse()` documented as system-wide in-use boolean: confirmed.
- Either API documented as a per-frame GPU/display release fence: no.
- CATransaction completion documented as CALayer contents read completion: no.
- AVSampleBufferDisplayLayer readiness documented as queue capacity/back-pressure: yes.
- AVSampleBuffer readiness documented as per-sample IOSurface release acknowledgement: no.
- A public, documented per-frame UIKit CoreAnimation consumer-release API identified in this pass: no.
- Runtime code changes, compile, IPA/TIPA, and device validation: not performed.


## 17. Critical path correction: AppleVTDecoder selects software images on UIKit (2026-12-10)

A direct read of the pinned Gecko revision's `dom/media/platforms/apple/AppleVTDecoder.cpp` and `.h` shows that the iOS decoder path does not currently select the IOSurface-backed output branch described as the hardware/native candidate in sections 3 and 13–16.

### 17.1 UIKit constructor forces the software-image path

In `AppleVTDecoder::AppleVTDecoder()`, the `MOZ_WIDGET_UIKIT` compile-time branch initializes:

```cpp
mUseSoftwareImages(true)
```

The alternate branch, used outside UIKit, derives this flag from the WebRender compositor type. The UIKit branch does not consult that compositor type and does not select IOSurface output based on hardware WebRender/native compositor availability.

Pinned source:
https://github.com/mozilla-firefox/firefox/blob/33d569888c777e03a147c8318550602589eca55d/dom/media/platforms/apple/AppleVTDecoder.cpp

### 17.2 Consequence for VideoToolbox output and frame conversion

Because `mUseSoftwareImages` is true on UIKit:

- `CreateOutputConfiguration()` requests `kCVPixelFormatType_420YpCbCr8Planar`, not the bi-planar NV12/P010 IOSurface configuration in its alternate branch.
- `OutputFrame()` enters the software-image branch, locks the CVPixelBuffer base address, reads three Y/Cb/Cr planes and their individual row strides, then calls `VideoData::CreateAndCopyData()` to copy the planes into Gecko-owned video image storage.
- The IOSurface-backed branch that calls `CVPixelBufferGetIOSurface()`, wraps it in `MacIOSurface`, and constructs `MacIOSurfaceImage` is the `else` branch and is not selected by this UIKit constructor setting.

This is a decisive correction to the assumption that ordinary iOS AppleVTDecoder output currently feeds the MacIOSurface/NativeLayerCA direct-attach path. The inspected decoder path instead performs a CPU-readable planar output and copy into Gecko image storage.

### 17.3 Scope boundary

This does not make the NativeLayerCA and IOSurface audits irrelevant. Other producers, SharedSurface/WebGPU, or future decoder configuration changes may still create IOSurface-backed external surfaces. It does mean that a native IOSurface bypass is not a direct optimization of the current ordinary UIKit AppleVTDecoder output path unless the decoder's software-image policy is changed.

Do not simply flip `mUseSoftwareImages` to false on UIKit: the existing EAGL importer still reaches the explicitly unimplemented UIKit `MacIOSurface::BindTexImage()` path, and the native compositor only handles frames that are actually promoted to external native surfaces. A blanket switch could therefore turn a working planar-copy path into an unsupported IOSurface import path.

### 17.4 Revised next implementation sequence

1. Trace the planar `VideoData::CreateAndCopyData()` result through `PlanarYCbCrImage`, `ImageContainer`, WebRender upload, and video compositing on UIKit. Determine where CPU copies, texture uploads, and color conversions occur.
2. Quantify which copies are unavoidable for iOS and which are duplicated by the optimized patch set.
3. Audit whether a CVPixelBuffer-backed frame can be retained as a VideoToolbox output object (not merely retain its IOSurface) and consumed through a proven iOS-native presentation route without relying on the unsupported EAGL importer.
4. Only consider changing `mUseSoftwareImages` after the complete UIKit presentation path, pixel formats, ownership, and release semantics are established.
5. Preserve the existing planar fallback until an alternate path passes source validation and device tests.

### 17.5 Status

- `MOZ_WIDGET_UIKIT` forces `mUseSoftwareImages(true)`: confirmed in pinned source.
- UIKit `CreateOutputConfiguration()` requests three-plane 8-bit planar YUV: confirmed.
- UIKit `OutputFrame()` copies Y/Cb/Cr into Gecko-owned storage through `VideoData::CreateAndCopyData()`: confirmed.
- The ordinary UIKit AppleVTDecoder output branch constructs `MacIOSurfaceImage`: no; that is the alternate branch.
- The previous IOSurface native-layer candidate is the current default iOS AppleVTDecoder route: no.
- A safe direct IOSurface decoder output path on iOS 15/16: not established.
- Runtime code changes, compile, IPA/TIPA, and device validation: not performed.


## 18. Confirmed UIKit decoded-frame copy path and a second macOS-only optimization gate (2026-12-10)

The pinned `dom/media/MediaData.cpp` confirms that the UIKit software-image path performs a second explicit copy into Gecko-owned image storage, and that the alternate MacIOSurfaceImage construction optimization is compiled only for `XP_MACOSX`.

Pinned source:
https://github.com/mozilla-firefox/firefox/blob/33d569888c777e03a147c8318550602589eca55d/dom/media/MediaData.cpp

### 18.1 The optional MacIOSurfaceImage conversion is macOS-only

Inside `VideoData::CreateAndCopyData()`, Gecko has an optimization branch guarded by `#if XP_MACOSX`. When a non-software WebRender compositor is available, it constructs `MacIOSurfaceImage`, builds `PlanarYCbCrData`, and calls `MacIOSurfaceImage::SetData()`. If successful, it returns that image directly.

UIKit does not define `XP_MACOSX`, so this branch is excluded from iOS builds regardless of whether the device is AArch64 or the compositor uses hardware WebRender. This is a separate platform gate from the `MOZ_WIDGET_UIKIT` software-image selection in AppleVTDecoder.

### 18.2 The normal UIKit path explicitly copies the decoded planes

Outside that macOS-only branch, `CreateAndCopyData()` creates a `PlanarYCbCrImage`, then calls `VideoData::SetVideoDataToImage(..., true /* aCopyData */)`. That helper constructs `PlanarYCbCrData` and calls `aVideoImage->CopyData(data)` when `aCopyData` is true.

Combined with section 17, the current iOS path is therefore:

1. VideoToolbox outputs three-plane 8-bit planar YUV because UIKit forces `mUseSoftwareImages(true)`.
2. AppleVTDecoder locks the CVPixelBuffer and exposes its Y, Cb, and Cr plane pointers and independent strides.
3. `VideoData::CreateAndCopyData()` selects the PlanarYCbCrImage path because its MacIOSurfaceImage fast path is guarded by `XP_MACOSX`.
4. `SetVideoDataToImage(..., true)` calls `PlanarYCbCrImage::CopyData()`, copying the decoded planes into Gecko-owned storage.

The `MediaStage::CopyDecodedVideo` performance recorder around this function also identifies this operation as decoded-video copy work; this is a useful instrumentation point for later measurements, not proof of a measured thermal cost.

### 18.3 Optimization implication

The immediate, source-supported optimization target for ordinary UIKit VideoToolbox output is not the NativeLayerCA IOSurface bypass. It is the CPU plane-copy and subsequent upload path, while preserving the CVPixelBuffer's valid read lifetime and all plane/color metadata.

Potential work items, in order:
- Trace `PlanarYCbCrImage::CopyData()` implementation and its allocation/reuse behavior on the UIKit allocator.
- Trace the resulting PlanarYCbCrImage through ImageBridge/TextureClient and WebRender upload to identify whether another full-frame copy occurs.
- Determine whether a safe ownership/adoption path can keep the VideoToolbox pixel buffer or its mapped planes alive long enough to avoid the first copy, without allowing VideoToolbox to recycle the source while Gecko reads it.
- If adoption is not safe, evaluate reusable Gecko-owned destination buffers and upload reuse before attempting a cross-process IOSurface path.
- Measure copy bytes, allocation churn, CPU time, GPU upload time, and thermal behavior on iOS 15/16 devices before choosing the change.

Do not remove `aCopyData=true` or simply retain the raw plane pointers after the callback. The current source frame lifetime and VideoToolbox pool-reuse contract must be preserved. A zero-copy/adopt path requires an explicit owner that retains the source CVPixelBuffer (or another documented lifetime token), plus a release point after all CPU/GPU consumers are finished.

### 18.4 Status

- UIKit excludes the `#if XP_MACOSX` MacIOSurfaceImage fast path: confirmed.
- UIKit uses `PlanarYCbCrImage` in `CreateAndCopyData()`: confirmed.
- The helper invokes `PlanarYCbCrImage::CopyData()` with `aCopyData=true`: confirmed.
- The full decoded-frame CPU copy into Gecko-owned planar image storage: confirmed.
- Whether ImageBridge/WebRender performs an additional full-frame copy or upload: not yet traced.
- Whether a source-buffer adoption path can safely retain VideoToolbox output buffers through downstream consumption: not yet established.
- Runtime code changes, compile, IPA/TIPA, and device validation: not performed.
