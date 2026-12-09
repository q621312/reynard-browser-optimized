# UIKit/EAGL MacIOSurface Consumer Build-Gate Audit — 01

Date: 2026-12-09

## Pinned source

- Gecko: `mozilla-firefox/firefox`
- Revision: `33d569888c777e03a147c8318550602589eca55d`
- Target: iOS 15/16, `MOZ_WIDGET_TOOLKIT=uikit`

This is a source/build-configuration audit only. No source patch or build was run.

## 1. Correction to the previous blocker description

The pinned source does contain a WebRender MacIOSurface renderer suitable for the UIKit build configuration:

- `gfx/webrender_bindings/moz.build` includes `RenderMacIOSurfaceTextureHost.cpp` and its header when the toolkit is either `cocoa` or `uikit`.
- `RenderMacIOSurfaceTextureHost.cpp` includes `GLContextEAGL.h` on non-macOS builds and implements IOSurface texture binding through the selected GL context.
- `gfx/layers/moz.build` also compiles `MacIOSurfaceTextureClientOGL.cpp`, `MacIOSurfaceTextureHostOGL.cpp`, `MacIOSurfaceImage.cpp`, and the MacIOSurface helpers for `uikit`.

Therefore, it is inaccurate to say that the entire MacIOSurface/WebRender consumer implementation is absent from UIKit. The renderer and TextureHost implementation sources are built for UIKit.

## 2. Actual missing dispatch gate

The concrete stock-source blocker is narrower:

- `gfx/layers/opengl/TextureHostOGL.cpp` includes `MacIOSurfaceTextureHostOGL.h` only under `#ifdef XP_MACOSX`.
- The `SurfaceDescriptor::TSurfaceDescriptorMacIOSurface` case in `CreateTextureHostOGL()` is also guarded by `#ifdef XP_MACOSX`.
- UIKit builds define the UIKit toolkit and use EAGL; they do not satisfy this macOS-only guard.

Thus the implementation object files may be present in the UIKit build, but the generic OGL TextureHost factory does not dispatch a MacIOSurface descriptor to them on iOS.

This is a factory/build-guard gap, not proof that simply widening the guard is sufficient. The descriptor still carries a numeric IOSurface ID, and cross-process import must use a valid transferable capability if the actual TextureClient/TextureHost route crosses a process boundary.

## 3. Existing EAGL/WebRender capability

The pinned `RenderMacIOSurfaceTextureHost.cpp` selects:

- `GLContextCGL.h` for `XP_MACOSX`;
- `GLContextEAGL.h` otherwise.

Its implementation obtains the IOSurface plane(s), creates/binds GL textures using the GL context's preferred MacIOSurface texture target, and exposes them to WebRender. The `gfx/webrender_bindings/moz.build` toolkit condition explicitly includes this renderer for UIKit.

This means the iOS consumer path is not a greenfield implementation. A future change can investigate enabling the existing MacIOSurface TextureHost factory path on UIKit, but only after the descriptor transport and import semantics are made safe.

## 4. Remaining blockers before a patch

1. Replace numeric-only cross-process descriptor transport with a validated IOSurfacePort capability for cross-process routes.
2. Update `TextureHostOGL.cpp` include and factory guards for the correct Darwin/UIKit target, while preserving the existing platform restrictions elsewhere.
3. Verify `MacIOSurface::LookupSurface` can construct the expected iOS surface from the received capability, not from an unsafe numeric-ID fallback.
4. Check the selected EAGL context supports the surface's pixel format, plane count, target, color range, and synchronization path on iOS 15 and 16.
5. Preserve fences/producer-consumer synchronization and ensure the IOSurface and port outlive all WebRender use.
6. Keep the existing planar YCbCr copy path as a safe fallback when transport/import is unsupported.
7. Build and test with both iOS 15 and iOS 16 deployment targets before considering the path viable.

## 5. Findings

| Item | Status |
|---|---|
| MacIOSurface TextureClient/TextureHost sources compiled for UIKit | **Yes, source build condition verified** |
| RenderMacIOSurfaceTextureHost compiled for UIKit | **Yes, source build condition verified** |
| EAGL-specific renderer path exists | **Yes, source inspected** |
| TextureHostOGL factory dispatch enabled for UIKit | **No, XP_MACOSX-only guard** |
| Existing numeric-ID descriptor safe for content/GPU cross-process route | **Not established; do not assume** |
| IOSurfacePort integrated into SurfaceDescriptorMacIOSurface | **No** |
| Widening the factory guard alone is sufficient | **No** |
| iOS 15/16 compile/runtime validation | **Not performed** |

## 6. Recommended implementation order

1. Design and implement the move-only IOSurfacePort field in the descriptor schema, update every producer/consumer, and add validity/error handling.
2. Add the UIKit factory dispatch to the already-built MacIOSurfaceTextureHostOGL implementation.
3. Validate EAGL import, synchronization, and frame lifetime with a minimal native IOSurface test before wiring AppleVTDecoder output.
4. Only then connect the native VideoToolbox NV12/P010 output path and implement an exceptional copy fallback.

No build should be triggered during the source-audit phase.
