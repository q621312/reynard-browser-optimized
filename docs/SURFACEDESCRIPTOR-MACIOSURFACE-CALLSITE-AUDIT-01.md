# SurfaceDescriptorMacIOSurface Producer and Consumer Inventory — 01

Date: 2026-12-09

## Pinned source

- Gecko: `mozilla-firefox/firefox`
- Revision: `33d569888c777e03a147c8318550602589eca55d`
- Target overlay: Reynard 0.24.3
- Branch: `audit/gecko-deep-optimization`

This inventory is based on pinned-source symbol search and file inspection. It is not a complete build-system proof for every platform configuration.

## 1. Descriptor schema

`gfx/layers/ipc/LayersSurfaces.ipdlh` defines `SurfaceDescriptorMacIOSurface` with a numeric `uint32_t surfaceId`, opacity, YUV color space, transfer function, and optional fence-holder ID. It does not carry a Mach send right or IOSurfacePort.

## 2. Producers and descriptor construction

| Source | Role | Audit note |
|---|---|---|
| `gfx/layers/opengl/MacIOSurfaceTextureClientOGL.cpp` | TextureData serialization | Constructs the descriptor from `mSurface->GetIOSurfaceID()`; this is the primary TextureClient producer. |
| `gfx/gl/SharedSurfaceIO.cpp` | Shared GL IOSurface | `SharedSurface_IOSurface::ToSurfaceDescriptor()` emits the numeric-ID descriptor. |
| `dom/webgpu/SharedTextureMacIOSurface.cpp` | WebGPU shared texture | Emits the numeric-ID descriptor with a fence-holder ID. |

All three producers need review if the descriptor schema changes. A transport design that only updates the video TextureData producer risks breaking non-video shared-surface/WebGPU paths or leaving inconsistent ownership semantics.

## 3. Consumers and descriptor inspection

| Source | Role | Audit note |
|---|---|---|
| `gfx/layers/opengl/TextureHostOGL.cpp` | TextureHost factory | Creates `MacIOSurfaceTextureHostOGL` from the descriptor under `XP_MACOSX`. |
| `gfx/layers/opengl/MacIOSurfaceTextureHostOGL.cpp` | TextureHost implementation | Resolves the numeric surface ID using `MacIOSurface::LookupSurface()`. |
| `gfx/layers/composite/TextureHost.cpp` | Generic dispatch | Routes the descriptor to the OGL texture-host factory. |
| `gfx/layers/ipc/ImageBridgeParent.cpp` | ImageBridge validation | Has a platform-guarded accepted-descriptor case. |
| `gfx/layers/RemoteTextureMap.cpp` | Remote texture retention | Recognizes MacIOSurface descriptors among texture types whose hosts are retained. |
| `gfx/gl/GLBlitHelper.cpp` | GL descriptor upload | Has a MacIOSurface descriptor lookup/blit branch under `XP_MACOSX`. |
| `dom/canvas/WebGLContext.cpp` | WebGL upload capability | Marks the descriptor uploadable only when `kIsMacOS` is true in the inspected source. |
| `gfx/vr/VRManager.cpp` / `gfx/vr/service/OpenVRSession.cpp` | VR texture-handle extraction | Read the numeric surface ID for a platform-specific VR path; these uses need compatibility review if the field changes. |

The `TextureHostOGL`, GLBlitHelper and WebGL cases are explicitly macOS-guarded in the pinned source. Do not infer that the stock iOS/UIKit build imports these descriptors merely because MacIOSurface classes exist or compile in some UIKit source lists.

## 4. Required change surface for an IOSurfacePort descriptor

A safe descriptor migration must coordinate:

1. IPDL schema and generated serialization for the move-only IOSurfacePort field.
2. All three producers above, with a deliberate policy for non-video producers.
3. TextureHost creation and IOSurface lookup, including null/invalid port handling.
4. ImageBridge/RemoteTexture validation and retention.
5. GLBlitHelper/WebGL upload capability declarations; keep unsupported iOS backends disabled until a real UIKit importer exists.
6. VR numeric-ID consumers and any other code that reads `surfaceId()`.
7. Equality, logging, tests, serialization round-trips, and non-Darwin compile guards.
8. The platform-specific TextureHost factory path. Adding an IPC capability alone does not create an iOS EAGL/WebRender importer.

## 5. Design boundary

The descriptor inventory confirms that IOSurfacePort integration is a cross-cutting IPC schema and consumer change, not a local edit to `MacIOSurfaceTextureData::Serialize()`.

Even after transport is implemented, iOS playback remains blocked from benefiting until a UIKit-compatible TextureHost/import path exists. The previous source audit found that the pinned `TextureHostOGL.cpp` MacIOSurface case is guarded by `XP_MACOSX`; that restriction must be addressed by a real iOS implementation, not by merely widening a preprocessor guard.

Do not implement a port-bearing descriptor and then claim the video path is optimized unless the receiving compositor can actually import and sample the IOSurface on iOS 15/16.

## 6. Status

- Primary video TextureData producer identified: **Yes**
- SharedSurface and WebGPU producers identified: **Yes**
- TextureHost, ImageBridge, RemoteTexture, GL/WebGL consumers identified: **Yes**
- VR numeric-ID consumers identified: **Yes**
- Full cross-reference of every generated/indirect descriptor use: **Still requires compiler/search validation**
- UIKit IOSurface TextureHost importer: **Not present in the inspected stock pinned path**
- Source patch or build: **None**
- Device/performance/thermal validation: **Not performed**

## 7. Next step

Audit the platform guards and build dependencies for `MacIOSurfaceTextureClientOGL`, `TextureHostOGL`, `MacIOSurfaceTextureHostOGL`, and WebRender's `RenderMacIOSurfaceTextureHost`. Determine the smallest real UIKit/EAGL consumer implementation needed before any IOSurfacePort transport patch is attempted.
