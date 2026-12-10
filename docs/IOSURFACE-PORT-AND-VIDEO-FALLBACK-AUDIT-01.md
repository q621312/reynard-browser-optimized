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
- RetainMachSendRight() failure propagation: no explicit serialization failure propagation found in the inspected IOSurfacePort ParamTraits patch.

This is a source-level finding only. It has not yet been confirmed by an actual compiler run. Do not label the overall build as failed until a build is attempted; label this as a deterministic constructor-signature mismatch in the inspected source/patch combination.

## Status

- Creation/serialization gap identified: yes.
- Port-aware TextureClient and SharedSurface producers confirmed: yes.
- WebGPU producer constructor mismatch identified: yes (source-level compile blocker; not compiler-run verified).
- Numeric-ID fallback confirmed: yes.
- VideoToolbox planar versus bi-planar output distinction confirmed: yes.
- Existing CPU helpers proven to cover native NV12/P010 fallback: no.
- Complete Mach/IOSurface/WebRender release proof: no.
- GLBlitHelper and VR consumer platform reachability: pending.
- Source fix committed: no.
- Compile/device/thermal validation: not performed.
