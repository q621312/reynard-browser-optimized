# Live Video Background Scheduling: Canvas, rVFC, Worker and MediaDecoder Audit

Pinned Gecko source: `FIREFOX_161_0_1_RELEASE`, commit `33d569888c777e03a147c8318550602589eca55d`.
This report continues the activity/visibility bridge audit. Source inspection only: no patches, builds, or device measurements.

## 1. Ordinary HTMLCanvasElement versus OffscreenCanvas

Pinned `dom/html/HTMLCanvasElement.cpp` confirms:
- `TransferControlToOffscreen()` creates `OffscreenCanvasDisplayHelper`, registers the placeholder canvas as a document activity observer, and calls `NotifyOwnerDocumentActivityChanged()`.
- `NotifyOwnerDocumentActivityChanged()` returns immediately when `mOffscreenDisplay` is null.
- Only when the canvas was transferred does it set the helper's presentation enabled state from `BrowsingContext::IsActive()`.

A normal DOM canvas using `getContext("webgl2")` has no `mOffscreenDisplay`. Its drawing context is not disabled by this callback. Therefore the previously audited OffscreenCanvas compositor-submit gate does not cover the user's inspected `#CanvasPlayer canvas` unless the page actually transferred it.

## 2. Hidden document throttles RAF/frame callbacks, not arbitrary JS execution

Pinned `dom/base/Document.cpp`:
- `UpdateVisibilityState()` changes the document visibility state and calls `NotifyActivityChanged()`.
- When hidden, it does not call `MaybeScheduleRendering()`; when visible, it schedules rendering and activates delayed media components.
- It forwards visibility changes to registered `WorkerDocumentListener` instances.
- `ShouldThrottleFrameRequests()` returns true for hidden documents, inactive PresShells, painting-suppressed documents, and hidden embedder elements.

This is a frame-request/rendering throttle, not a universal script/worker kill switch. It does not prove that all timers, message handlers, worker loops, WebSocket/network processing, WebCodecs callbacks, or page-owned work stop. Existing TimeoutManager background policies and worker-specific policies are separate controls.

## 3. Worker visibility notification is cooperative, not worker termination

Pinned `dom/workers/WorkerDocumentListener.cpp`:
- The listener receives `Document::UpdateVisibilityState()` visibility changes.
- It dispatches a `VisibleRunnable` to the worker thread.
- The runnable calls `WorkerGlobalScope::OnDocumentVisible(visible)`.

This is a visibility notification to the worker global scope, not evidence that the worker is frozen or terminated. A worker can react to visibility in page script; the browser-side notification alone does not guarantee a custom worker loop stops. Worker runtime scheduling and timer throttling need separate verification.

## 4. HTMLMediaElement visibility feeds the decoder's video decode policy

Pinned `dom/media/mediaelement/HTMLMediaElement.cpp`:
- `IsActuallyInvisible()` returns true if the element is disconnected, outside the viewport, or the owner document is hidden; PiP is treated as visible.
- `NotifyDecoderActivityChanges()` forwards four pieces of state to `MediaDecoder::NotifyOwnerActivityChanged()`: owner invisible, connected, document in background, and pending video-frame callbacks.
- Document visibility changes call `NotifyOwnerDocumentActivityChanged()`, which recalculates media suspension and decoder activity.

Pinned `dom/media/MediaDecoder.cpp`:
- `SetElementVisibility()` stores the four states and calls `UpdateVideoDecodeMode()`.
- The decoder may use `VideoDecodeMode::Suspend` when the owner is invisible.
- It keeps decoding Normal when media is not seekable, suspend-tainted, visually cloned, disconnected, explicitly allowed background video decoding, or otherwise protected by its policy.
- Pending rVFC callbacks force Normal only while the owner is **not** in the background. Thus pending callbacks alone do not force normal video decoding for a background document.
- This is video-decode policy; it is distinct from the HTMLMediaElement suspension policy governing whether media playback/audio itself is suspended.

Important qualification: this policy applies to Gecko's HTMLMediaElement decoder. It does not establish behavior for a page that decodes through JS/WASM/WebCodecs and renders into a regular WebGL canvas.

## 5. requestVideoFrameCallback does not imply continued background full-rate decoding

Pinned `dom/media/mediaelement/HTMLVideoElement.cpp`:
- rVFC registration/cancellation updates decoder activity when pending callback state changes.
- The presented-frame callback code explicitly notes that video elements outside the DOM or not visible can still advance in the background, even without composition, and the presented-frame count tracks that advancement.
- But the decoder policy above does not allow pending rVFC callbacks to keep full decoding active merely because callbacks remain queued while the owner is backgrounded; the background/invisibility policy still applies.

This distinction matters: frame advancement/callback bookkeeping, video decode mode, and compositor presentation are three different things. The source alone does not tell us the actual callback cadence on iOS for a given live site.

## 6. Implications for the observed WebGL2 live stream

Known from the user's earlier page inspection: `#CanvasPlayer canvas` was a WebGL2 canvas. That alone does not identify its producer.

Possible architectures remain:
1. HTMLVideoElement/MSE feeding a canvas or texture.
2. WebCodecs VideoFrame objects uploaded to WebGL.
3. JS/WASM demux/decode feeding WebGL.
4. A worker-owned OffscreenCanvas transferred to the DOM.
5. A hybrid of the above.

The existing Gecko HTMLMediaElement decode visibility policy can help architecture 1, but it does not automatically control 2–4. The OffscreenCanvas display gate only suppresses presentation commits, not producer work. A regular main-thread WebGL canvas is not directly disabled by the canvas activity observer.

## 7. Optimization direction — no patch yet

Do not globally disable WebGL, stop workers, or force all background media to suspend. Those actions could break audio, streaming state, PiP, reconnect logic, or page compatibility.

The next useful implementation target, after runtime identification, is a **selective visual-work policy**:
- preserve audio output and media timeline where requested;
- avoid submitting/compositing frames that cannot be seen;
- pause only a known visual-only producer (e.g. page-owned RAF/worker loop) when backgrounded;
- resume cleanly on foreground without losing decoder state or stream continuity;
- keep PiP and audio-only cases exempt.

Before implementing this, collect a bounded runtime profile on the actual stream: DOM media elements and readyState/currentTime, MSE/WebCodecs presence, canvas transfer/worker ownership, RAF/timer/worker activity, decoder output and dropped-frame deltas, and foreground/background transition behavior. Use aggregate snapshots or short controlled profiling windows, not permanent polling or per-frame logging.

## Status

- Ordinary canvas vs OffscreenCanvas boundary: Audited.
- Document frame-request throttling: Audited.
- Worker visibility notification: Audited; worker execution suspension not established.
- HTMLMediaElement → MediaDecoder video visibility policy: Audited.
- rVFC and background video decode interaction: Audited at source level; runtime cadence unknown.
- User's exact live-stream producer: Not identified.
- Code changes: None.
- Build: Not started.
- Device/thermal verification: Not performed.
