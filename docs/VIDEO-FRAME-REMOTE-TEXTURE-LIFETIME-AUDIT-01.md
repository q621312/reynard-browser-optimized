# Gecko Video Frame and Remote Texture Lifetime Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `dom/media/VideoFrameContainer.h`
  - `dom/media/VideoFrameContainer.cpp`
  - `gfx/layers/ImageContainer.h`
  - `gfx/layers/ImageContainer.cpp`
  - `gfx/layers/RemoteTextureMap.h`
  - `gfx/layers/RemoteTextureMap.cpp`

## 1. VideoFrameContainer replaces current frame sets; it does not itself implement a deep video-frame queue

`VideoFrameContainer::SetCurrentFramesLocked()` reads the previous images into owning references, then sets the new current image set or clears host images. `ClearFutureFrames()` selects the current/last due image and replaces the image set with one frame. This is distinct from the decoder's upstream VideoQueue and compositor's downstream texture retention.

The temporary owning references are intentional: the source comments explain they defer destruction until it is safe and avoid lock-order/deadlock problems.

Do not remove these references or reduce image set lifetime without proving the producer/consumer and compositor synchronization requirements.

## 2. ImageContainer has explicit texture recycling and cached-resource release

`ImageContainer` creates a `BufferRecycleBin`, can create planar YCbCr/RGB images through an image client or recycle allocator, and exposes `ClearCachedResources()`. When a single-image texture recycler exists, it shrinks to its minimum size; otherwise the recycle bin clears recycled buffers.

This is a potential memory/allocations tradeoff. Aggressive clearing during continuous playback could cause repeated buffer allocation and upload work. Never invoke it per frame.

## 3. RemoteTextureMap recycles textures with bounded bins

The pinned `RemoteTextureMap.cpp` defines recycle-bin limits:
- shared textures: up to 21;
- non-shared texture data: up to 7.

When an old texture must be expired, the oldest entry is popped. Recycling is also controlled by `gfx.remote.texture.recycle.disabled`. Non-recyclable shared surfaces are rejected from recycling.

This is a concrete reuse mechanism. Reducing these limits on old iPhones may lower retained memory but increase allocations; increasing them may reduce allocation churn but retain more memory. The correct value depends on resolution, format, number of concurrent players/tabs and memory pressure.

## 4. Remote texture lifetime follows compositor references

When new textures are pushed, RemoteTextureMap tracks waiting, using and releasing holders. Textures remain in use while WebRender/compositor references exist. When compositable references reach zero, holders can move into the releasing queue and be recycled. Releasing TextureHosts outside the monitor avoids holding the map lock during destruction.

This lifecycle is synchronization-sensitive. Do not force-release old textures based only on a newer frame ID; the compositor may still be using them.

## 5. Buffer snapshot path can explicitly copy pixels

The audited `GetLatestBufferSnapshot()` path handles shared textures by asking for a snapshot. For a buffer texture host it allocates a new shared-memory buffer and copies each row with `memcpy`.

This is a specific snapshot/readback-like copy path, not proof that ordinary video compositing uses it every frame. It should only be optimized if the live player actually calls this API at high frequency.

## 6. Diagnostic implications

For a fixed live-stream test, useful aggregate evidence includes:
- current frame dimensions and format;
- ImageContainer dropped-image count and frame delay;
- texture allocation versus recycle hits/misses;
- number of waiting/using/releasing holders;
- recycle-bin occupancy and evictions;
- IOSurface/shared texture reuse versus recreation;
- compositor reference lifetime;
- whether GetLatestBufferSnapshot is called during playback.

Any diagnostics must be opt-in and aggregate counters at lifecycle transitions, not per-frame logging.

## Optimization decision

No code patch is proposed.

Potential evidence-gated work:
1. Tune recycle-bin capacity by device memory class only if measured allocation churn or memory pressure justifies it.
2. Avoid unnecessary ClearCachedResources calls while playback remains active.
3. Verify the active VideoToolbox path stays on IOSurface-backed GPU surfaces and avoids CPU buffer descriptors.
4. Identify any high-frequency buffer snapshot path before changing it.
5. Check whether frame queues retain obsolete future frames beyond what playback scheduling requires.

Do not:
- reduce compositor safety references;
- release textures before compositor refs reach zero;
- disable recycling globally;
- clear image caches per frame;
- claim that video frames use ImageLib SurfaceCache;
- claim that GetLatestBufferSnapshot is part of every video frame.

## Validation status

- Exact pinned source inspected: yes.
- VideoFrameContainer/ImageContainer/RemoteTextureMap lifecycle documented: yes.
- Decoder VideoQueue internals fully audited: no.
- Actual live player path identified: no.
- Patch implemented: no.
- Build/device validation: not applicable.
- Thermal/power improvement measured: no.
