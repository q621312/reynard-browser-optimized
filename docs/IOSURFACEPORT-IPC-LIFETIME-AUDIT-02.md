# IOSurfacePort IPC Ownership and Integration Audit — 02

Date: 2026-12-09

## Pinned source

- Gecko repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Target: Reynard 0.24.3, iOS 15/16, UIKit/EAGL
- Audit branch: `audit/gecko-deep-optimization`

This is a source-only audit. No production patch, build, or device test was performed.

## 1. Important integration discrepancy

The pinned upstream `gfx/layers/opengl/MacIOSurfaceTextureClientOGL.cpp` still serializes a `SurfaceDescriptorMacIOSurface` containing only:

- `surfaceId`
- `isOpaque`
- YUV color space
- transfer function
- optional fence-holder ID

The matching `LayersSurfaces.ipdlh` definition also contains only the numeric `surfaceId`; it does not contain an `IOSurfacePort`.

The pinned `MacIOSurfaceTextureHostOGL.cpp` resolves the descriptor with `MacIOSurface::LookupSurface(surfaceId, ...)`.

The standalone `IOSurfacePort` type exists in `gfx/layers/ipc/IOSurfacePort.h/.cpp`, but the inspected upstream usage is in the NativeLayer remote IPC path, not in `SurfaceDescriptorMacIOSurface` or `MacIOSurfaceTextureData`.

**Repository-state check:** the current `audit/gecko-deep-optimization` tree contains no IOSurfacePort/MacIOSurface TextureData integration patch. Its only related overlay patches are the Apple decoder, UIKit app-shell, process-priority, and audio-mixing patches. Therefore an earlier audit note describing IOSurfacePort as already called by the TextureData serializer is not reflected in the current committed patch set. Treat that as a design/proposed change, not an implemented repository change, until the patch is added and visible in the tree.

## 2. IOSurfacePort ownership semantics

Pinned `IOSurfacePort.h/.cpp` establishes:

- `IOSurfacePort` owns a `UniqueMachSendRight`.
- `FromSurface()` wraps the result of `IOSurfaceCreateMachPort()` in that RAII owner.
- `GetSurface()` calls `IOSurfaceLookupFromMachPort()`; the source explicitly notes that this lookup does not consume the port.
- `MachSendRightDeleter` releases the send-right user reference with `mach_port_deallocate()`.
- The type's IPDL helper is move-only: `ParamTraits::Write()` moves the send right into `WriteParam()`; `Read()` reconstructs the owning right.

The IPC message path is also move/consume based:

1. `Message::WriteMachSendRight()` stores the moved right in `attached_send_rights_`.
2. Darwin IPC transport moves/transfers attached rights with the message.
3. `Message::ConsumeMachSendRight()` moves the selected right into the receiver's `UniqueMachSendRight` and replaces the message slot with null.
4. If a right remains attached to a message and is not consumed, the message's RAII-owned attachment is destroyed with the message.
5. After successful consumption, the receiver owns the send right and its lifetime is governed by the receiver-side `UniqueMachSendRight`.

This supports the general RAII transfer model. It does not, by itself, prove that a proposed new SurfaceDescriptor field is correctly wired through every IPDL actor, brokered IPC mode, and error path.

## 3. Failure and validity gap

The pinned `IOSurfacePort::FromSurface()` does not test whether `IOSurfaceCreateMachPort()` returned `MACH_PORT_NULL`. The public type also has no explicit `IsValid()` helper.

The current `MachPortHelper` supports comparison against null, and the `UniqueMachSendRight` owner can therefore be checked without releasing it. A narrow validity API is feasible, but it must be added with the type and all call sites updated.

A null/invalid port must not be represented as a successful cross-process surface descriptor. The receiver must not silently fall back to numeric IOSurface ID lookup for a cross-process route.

## 4. What a complete integration must change

A real SurfaceDescriptor transport change requires all of the following, not just changing one Serialize() call:

1. Extend `SurfaceDescriptorMacIOSurface` in `gfx/layers/ipc/LayersSurfaces.ipdlh` with a move-only IOSurfacePort field (and update the required IPDL `using` declaration).
2. Update every constructor/producer of `SurfaceDescriptorMacIOSurface`, including MacIOSurfaceTextureData, GL/shared-surface producers, and any other call sites found by source search.
3. Update `MacIOSurfaceTextureData::Serialize()` to transfer the retained port rather than create a new port on every serialization.
4. Update `MacIOSurfaceTextureHostOGL` to resolve from the received port, validate the lookup, and preserve color/opacity/fence metadata.
5. Audit equality/comparison, descriptor logging, serialization round-trips, and platform guards.
6. Establish port lifetime across TextureClient serialization, TextureChild actor creation, IPC message queueing, receiver deserialization, TextureHost lifetime, and actor teardown.
7. Define a safe failure policy for port creation and receiver lookup failure. Early validation reduces risk but cannot guarantee receiver-side lookup success.
8. Preserve the existing safe CPU-backed image route for unsupported or failed transport. For a VideoToolbox session producing NV12/P010, the fallback must explicitly convert the bi-planar planes into the three-plane YCbCr contract; the existing three-plane software output branch is not a drop-in fallback.
9. Validate both content→parent and content→GPU routes, GPU-process restart/reconnect, actor recreation, and iOS 15/16 deployment builds.

## 5. Performance and correctness boundaries

- Do not use numeric IOSurface ID lookup as a cross-process fallback.
- Do not create a new Mach send right for every repeated serialization if the same capability can be retained and transferred safely.
- Do not assume a valid sender-side port guarantees receiver-side IOSurface lookup.
- Do not change the normal frame cadence, pixel format, color metadata, or video quality.
- Do not implement a per-frame CPU conversion on the normal successful port path.
- Do not claim zero-copy or thermal improvement from source inspection alone.

## 6. Findings and status

| Item | Status |
|---|---|
| IOSurfacePort is RAII-owned | Pinned-source audited |
| IPC Write/Read uses move ownership | Pinned-source audited |
| Message attachment is consumed by move and null replacement | Pinned-source audited |
| Unconsumed attached rights are RAII-owned by Message | Pinned-source audited |
| FromSurface checks for MACH_PORT_NULL | **No** |
| SurfaceDescriptorMacIOSurface currently carries IOSurfacePort | **No** |
| MacIOSurfaceTextureData currently serializes IOSurfacePort in this branch | **No** |
| End-to-end TextureHost port lookup integration | **Not implemented in this branch** |
| NV12/P010 exceptional copy fallback | Design only; not implemented |
| iOS 15/16 compile/device/performance validation | Not performed |

## 7. Next source-audit step

Before writing the transport patch, enumerate every `SurfaceDescriptorMacIOSurface` constructor and deserializer in the pinned Gecko tree, then trace GPU-process and content-process actor teardown/restart. This is needed to make the IPDL schema change complete and to avoid breaking non-VideoToolbox producers such as shared GL surfaces.

No build should be triggered during this audit phase.
