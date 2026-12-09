# WebCodecs Worker Scheduling and WebGL Upload Cost Audit 01

Date: 2026-12-09
Repository: q621312/reynard-browser-optimized
Branch: audit/gecko-deep-optimization
Gecko pin: FIREFOX_161_0_1_RELEASE
Gecko commit: 33d569888c777e03a147c8318550602589eca55d

## Scope

Audit the pinned Gecko source for dedicated-worker freeze behavior, WebCodecs VideoDecoder decode/output ownership, and the WebGL2 TexImage source upload path. Focus on whether backgrounding a Reynard tab is sufficient to stop worker-driven WebCodecs and WebGL work.

Source audit only. No patch, build, instrumentation, or device measurement.

## Findings

### 1. Worker freeze is a distinct lifecycle operation, not proof that every hidden tab worker is frozen

`WorkerPrivate::Freeze()` sets parent-frozen state and dispatches `FreezeRunnable`. `FreezeInternal()` marks the worker frozen, freezes its ClientSource, freezes child workers, and suspends/freezes the worker TimeoutManager.

This is meaningful: when the worker is actually frozen, its worker timers are suspended/frozen and child workers inherit freeze propagation.

However, the reviewed implementation does not prove that the ordinary GeckoView `docShellIsActive=false` transition necessarily invokes `WorkerPrivate::Freeze()` for every dedicated worker. Worker freeze and docshell/PresShell inactivity must not be conflated. Therefore we cannot claim that setting a tab inactive automatically stops its worker-based JS/WASM decode loop.

A future source trace must identify the exact caller(s) of `WorkerPrivate::Freeze()` and the condition connecting those callers to GeckoView background state. Until then, the safe conclusion is: workers have a freeze mechanism, but its activation for this host transition is not established.

### 2. WebCodecs VideoDecoder is an independent decode pipeline

The pinned `VideoDecoder::DecodedDataToOutputType()` converts decoded `MediaData` frames to `VideoFrame` objects using `VideoFrame::CreateFromImage()`. Each returned frame retains an image resource through the VideoFrame resource object.

The inspected WebCodecs implementation does not show a direct call into `MediaDecoder::UpdateVideoDecodeMode()` when the owner document becomes invisible. That background video policy is attached to the HTMLMediaElement/MediaDecoder owner-visibility path.

Consequently, do not assume that HTMLVideoElement's hidden-element decode suspension automatically suspends WebCodecs VideoDecoder instances in a page worker or window. A separate explicit WebCodecs lifecycle policy would need to be demonstrated before modifying it.

### 3. WebGL2 upload has a measurable fast-path miss signal already

In `ClientWebGLContext::TexImage()`, a source descriptor is tested for GPU-side upload eligibility. If the descriptor type is unsupported, the GPU upload implementation is missing, or the source/format/state constraints prevent blitting, Gecko emits:

`EnqueuePerfWarning("Missed GPU-copy fast-path: %s", ...)`

It then attempts to obtain a source surface and convert it to a data surface for CPU upload. For shared-memory descriptor cases, the content process allocates a new WebGL-side shared-memory segment and copies the bytes with `Memcpy()` before sending the upload IPC.

This is a high-value diagnostic clue. It means a targeted, opt-in capture of existing WebGL performance warnings (aggregated by reason, not per frame) can establish whether a page is repeatedly missing the GPU-copy path without adding new per-frame logging.

Do not globally enable verbose WebGL logging. The diagnostic should be opt-in, bounded in duration, and aggregate counts by fallback reason.

### 4. VideoFrame lifetime must remain owned by the page

WebCodecs decoded output frames are created around the decoded image. The frame retains that image resource until close/GC lifecycle releases it. WebGL upload also retains an image/surface as needed until the asynchronous remote upload has completed (the code uses keep-alive references and a ping completion).

This is correct resource lifetime management, not itself a leak. A page that queues frames without closing/releasing consumed frames can increase outstanding image/surface memory. Browser code must not forcibly close a VideoFrame while page script may still use it.

### 5. Implications for the observed live page

The fact that the page uses a regular WebGL2 canvas does not identify whether:
- decode happens in an HTMLVideoElement and its frames are uploaded to WebGL;
- decode happens in WebCodecs and VideoFrame is uploaded;
- JS/WASM performs decode in a worker and uploads ImageData/ArrayBuffer;
- an OffscreenCanvas worker owns rendering;
- the page combines several paths.

The strongest current next step is an opt-in, short-duration runtime classification and diagnostics capture on the target iOS device. Prefer:
- one-time presence/creation checks for VideoDecoder and Worker;
- aggregate counts for WebGL texImage/texSubImage calls and dimensions;
- aggregate existing GPU-copy fast-path miss reasons if accessible;
- distinguish HTMLVideoElement rVFC from page RAF/timer loop;
- capture outstanding VideoFrame queue depth only if page-level instrumentation is possible.

No instrumentation should be installed by default, should log every frame, or should alter frame scheduling.

## Candidate actions (not implemented)

1. Trace all call sites of WorkerPrivate::Freeze and prove whether GeckoView's background transition reaches them.
2. Build a removable opt-in diagnostics layer to collect aggregate WebGL fast-path miss reasons and API usage for a short test window.
3. Identify the user's page decode path before adding any background pause logic.
4. If repeated GPU fast-path misses are confirmed, investigate the exact source descriptor/format constraint; do not globally disable GPU uploads or force CPU/GPU paths.
5. Preserve background audio, PiP, foreground restore, resolution, color, and frame cadence.

## Status

- Worker freeze implementation: audited.
- Worker freeze activation from GeckoView inactive transition: not established.
- WebCodecs output and VideoFrame ownership: audited.
- WebGL upload fast-path miss and CPU fallback: audited.
- Runtime page classification: pending.
- Patch: none.
- Build: not started.
- Device/thermal A-B: not done.
