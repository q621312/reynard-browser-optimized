# Live Video: WebCodecs, VideoFrame and WebGL Upload Audit 01

Date: 2026-12-09
Repository: q621312/reynard-browser-optimized
Branch: audit/gecko-deep-optimization
Gecko source pin: FIREFOX_161_0_1_RELEASE
Gecko commit: 33d569888c777e03a147c8318550602589eca55d

## Scope

Trace the pinned Gecko implementation for WebCodecs VideoDecoder/VideoFrame to WebGL texture upload, compare it with HTMLMediaElement background video-decode policy, and identify what is and is not established for the user's observed ordinary WebGL2 live player.

This is source audit only. No runtime instrumentation, code patch, build, or device measurement was performed.

## Findings

### 1. WebCodecs VideoFrame has a direct WebGL upload entry

The WebGL texture-source adapter in `dom/canvas/WebGLTextureUpload.cpp` has a dedicated `FromVideoFrame()` path. It calls `nsLayoutUtils::SurfaceFromVideoFrame()`, then routes the result through `FromSurfaceFromElementResult()`.

`ClientWebGLContext::TexImage()` explicitly dispatches VideoFrame and OffscreenCanvas sources separately from HTML DOM elements and ImageBitmap. Thus the following web workload is possible in principle:

- JS obtains/creates a VideoFrame;
- JS calls WebGL `texImage2D` / `texSubImage2D` with that VideoFrame;
- Gecko resolves a surface/image representation and uploads or shares it to the WebGL process.

This proves API plumbing exists. It does not prove the user's live page uses WebCodecs or VideoFrame; the observed `#CanvasPlayer canvas` and WebGL2 context alone cannot distinguish WebCodecs, HTMLVideoElement, JS/WASM decode, or a proprietary pipeline.

### 2. WebGL upload can avoid a CPU copy, but fallback paths exist

`FromSurfaceFromElementResult()` first tries to retain a `layers::Image` surface descriptor. For supported descriptor types, `ClientWebGLContext::TexImage()` can pass a descriptor to the WebGL side, where the implementation attempts the fast GPU-side upload/blit path.

If no descriptor is available, the source may be converted to a data surface with `GetDataSurface()`. If the descriptor cannot use the fast path, the caller may fall back to a source surface/data upload. The implementation also contains explicit shared-memory transport and memcpy for some buffer descriptor cases.

Therefore:
- a VideoFrame-to-WebGL upload is not inherently a CPU readback;
- it is not guaranteed zero-copy either;
- descriptor type, upload format, color-space/pixel-store state, target/format compatibility, and GPU-process support determine the actual route;
- a per-frame upload can still consume GPU bandwidth and synchronization time even when it avoids a CPU memcpy.

The audit does not establish which branch is used on iOS for a particular page. The existing earlier Canvas/WebGL upload audit remains relevant for descriptor eligibility and fallback details.

### 3. VideoFrame lifetime is a real resource-management concern

`VideoFrame::CreateFromImage()` retains an internal resource referencing a `layers::Image`. VideoFrame release/close paths call `CloseIfNeeded()`; the implementation comments explicitly state that VideoFrame should release promptly because it may hold a large-size image.

This makes application behavior important:
- retaining every VideoFrame in a JS array/queue can retain large image resources;
- failing to call `close()` promptly, or allowing frames to accumulate across asynchronous stages, can increase memory pressure and surface lifetime;
- cloning/transferring frames and keeping GPU upload work outstanding may extend resource lifetime.

This is a risk model, not proof of a leak in the user's page. Do not add browser-side forced frame closure: ownership belongs to the web application and forcibly closing a frame still in use would break correctness.

### 4. HTMLMediaElement's background decode policy does not automatically cover WebCodecs

The pinned `MediaDecoder::UpdateVideoDecodeMode()` evaluates owner visibility, connection, background state, pending rVFC callbacks, forced-hidden state, background-video-decoding allowance, suspend taint, and secondary video output. When appropriate, it sends `VideoDecodeMode::Suspend` to the media state machine. The state machine applies the mode asynchronously and uses a suspend delay before stopping video decode.

The HTMLMediaElement/rVFC activity path calls decoder activity updates when callbacks are scheduled, cancelled, or finished. The decoder has a special case for pending callbacks while in the foreground; background callbacks do not automatically force the same normal decode mode.

This policy belongs to the HTMLMediaElement/MediaDecoder pipeline. WebCodecs exposes a separate `VideoDecoder` and `VideoFrame` API pipeline. The reviewed code does not establish that HTMLMediaElement visibility-driven `UpdateVideoDecodeMode()` controls a page's independent WebCodecs decoder. Treating the HTML media policy as a universal background WebCodecs throttle would be incorrect.

### 5. What this means for the user's live player

The observed facts currently available are:
- the player renders into a normal canvas with a WebGL2 context;
- the same stream is smooth in desktop Chrome;
- iOS/Reynard has shown significant heat in the user's tests.

Those facts do not identify the decode path. The next useful step is runtime classification, not a speculative patch.

A minimal, bounded page-side probe should determine:
1. whether an HTMLVideoElement exists and whether it has `srcObject`, `src`, or active `MediaSource`;
2. whether `VideoDecoder` is present and instantiated;
3. whether workers are created and whether their scripts use WebCodecs, WASM, WebGL, or WebGPU;
4. whether the render loop is driven by `requestAnimationFrame`, `requestVideoFrameCallback`, timers, or worker messages;
5. whether texture updates use `texImage2D` repeatedly or allocate once and use `texSubImage2D`;
6. whether VideoFrame objects are promptly closed after upload/consumption.

Do not monkey-patch every WebGL call or log each frame. Prefer one-time API-presence checks, wrapped call counters aggregated over a short fixed observation window, and explicit user-triggered snapshots. Any probe must be opt-in and removable.

## Candidate optimization directions (not yet implemented)

1. First classify the actual stream pipeline on the target iOS device.
2. If the page repeatedly reallocates textures, investigate whether the web application can reuse fixed-size textures and use sub-image updates without changing image quality.
3. If it uses VideoFrame, check frame close/ownership behavior and avoid browser-side ownership interference.
4. If CPU data-surface fallback is confirmed, investigate the exact descriptor/format constraint causing fallback before changing Gecko.
5. If JS/WASM decode is confirmed, profile CPU time and scheduling separately from Gecko's native HTMLMediaElement decoder.
6. Preserve frame rate, resolution, color fidelity, audio continuity, PiP, and foreground restoration.

## Status

- Source audit: complete for the paths listed above.
- Runtime classification of the user's stream: not done.
- Patch: none.
- Apply check: not applicable.
- Build: not started.
- Device verification / thermal A-B: not done.

No source behavior has been changed by this report.
