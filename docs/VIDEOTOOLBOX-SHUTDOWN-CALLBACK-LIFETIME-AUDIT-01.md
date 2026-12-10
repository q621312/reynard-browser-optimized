# VideoToolbox Shutdown Callback Lifetime Audit

Date: 2026-12-10

## Scope

This audit examines the callback object lifetime in the pinned Gecko source:

- Repository: `mozilla-firefox/firefox`
- Revision: `33d569888c777e03a147c8318550602589eca55d`
- File: `dom/media/platforms/apple/AppleVTDecoder.cpp`

It is a source/API contract audit. It does not claim a use-after-free has been reproduced, and it does not add a speculative shutdown patch.

## Observed callback ownership

`InitializeSession()` constructs:

```cpp
VTDecompressionOutputCallbackRecord cb = {PlatformCallback, this};
```

The decompression session therefore receives a raw `AppleVTDecoder*` as
`decompressionOutputRefCon`.

When VideoToolbox invokes `PlatformCallback()`, the callback immediately
casts that raw value to `AppleVTDecoder*`. It then may call
`OnDecodeError()` or `OutputFrame()`. The callback's per-frame
`AppleFrameRef` is separately owned by a `UniquePtr`; that per-frame owner
does not retain the decoder object.

`AppleVTDecoder::Shutdown()` captures a strong `RefPtr<AppleVTDecoder>`
for the task-queue shutdown lambda. This keeps the decoder alive through
`ProcessShutdown()` itself, but it does not independently establish that
all VideoToolbox callbacks have stopped before the shutdown lambda releases
its strong reference.

## Current shutdown sequence

The pinned `ProcessShutdown()` currently:

1. Calls `VTDecompressionSessionInvalidate(mSession)`.
2. Resets `mSession`.
3. Resets `mFormat`.

It does not explicitly call `WaitForAsynchronousFrames()` before
invalidation.

`mIsFlushing` is checked in `OutputFrame()` to suppress frame publication
during flush/shutdown. That check does not by itself protect the raw decoder
pointer dereference at the start of `PlatformCallback()`, nor the
`OnDecodeError()` call on callback error.

## Apple API contract reviewed

Apple documents `VTDecompressionSessionWaitForAsynchronousFrames()` as
waiting for any and all outstanding asynchronous and delayed frames to
complete. A successful return is therefore the clearest documented
quiescence point available in the APIs reviewed.

Apple documents `VTDecompressionSessionInvalidate()` as deterministic,
orderly teardown. The public documentation reviewed does not explicitly say
that its return guarantees every already-submitted output callback has
finished, nor does it describe a callback-refcon release hook.

Sources:

- https://developer.apple.com/documentation/videotoolbox/vtdecompressionsessionwaitforasynchronousframes%28_%3A%29
- https://developer.apple.com/documentation/videotoolbox/vtdecompressionsessioninvalidate%28_%3A%29
- https://developer.apple.com/documentation/videotoolbox/vtdecompressionsessiondecodeframe%28_%3Asamplebuffer%3Aflags%3Aframeoptions%3Aframerefcon%3Ainfoflagsout%3A%29

The DecodeFrame contract also states that a submission error produces no
callback; a successful submission does produce a callback, synchronously or
asynchronously depending on the selected flags/options. This supports
per-frame ownership transfer, but does not alone prove session-level
shutdown callback quiescence after an unsuccessful wait.

## Risk assessment

The code contains a lifetime boundary that deserves hardening or stronger
platform evidence: the callback user-data pointer is non-owning, while the
decoder object may be released after the shutdown task completes.

This is a potential lifetime hazard, not a demonstrated UAF. The public
Invalidate wording is insufficient to prove that a callback can occur after
invalidation returns; equally, it is insufficient to use as a documented
callback barrier.

## Safe design directions to evaluate before changing code

1. **Wait before invalidation:** call
   `VTDecompressionSessionWaitForAsynchronousFrames()` while the decoder and
   session are still alive, then invalidate and release the session. This
   gives a documented barrier when the wait succeeds. Its failure path still
   needs an explicit ownership strategy; simply logging and continuing would
   not solve the uncertainty.
2. **Per-frame strong ownership:** have each accepted frame's callback context
   retain the decoder until its callback consumes that context. The callback
   must obtain the decoder from that retained per-frame context rather than
   dereferencing the session's raw decoder refcon first. Immediate submission
   errors must release the context locally. This needs careful cycle and
   multi-frame callback analysis.
3. **Callback gate/refcount:** track accepted in-flight callbacks and prevent
   object destruction until the count reaches zero. The design must account
   for synchronous callbacks, immediate submission errors (no callback),
   wait failures, invalidation, and avoiding deadlock when shutdown runs on
   the same queue needed by callback completion.

Do not add a bare unconditional wait without reviewing the failure behavior
and shutdown responsiveness. Do not claim that setting `mIsFlushing` alone
protects the decoder object's lifetime.

## Status

- Source and callback flow inspected at the pinned Gecko revision.
- Apple public API wording reviewed.
- No source patch added in this audit.
- No Gecko/iOS build, TIPA packaging, device test, or thermal measurement
  performed.

Next step: select and prove one lifetime strategy across normal shutdown,
flush failure, drain failure, immediate decode submission error, synchronous
callback, asynchronous callback, and decoder recreation.


## Selected implementation: per-frame strong ownership

The source review supports the per-frame ownership design as the least invasive way to remove the session-level raw decoder pointer:

1. AppleFrameRef now carries a RefPtr<AppleVTDecoder>. It is created from RefPtr<AppleVTDecoder>(this) for each submitted sample.
2. PlatformCallback() first adopts sourceFrameRefCon into its UniquePtr, validates the frame context, and obtains the decoder from the strong reference. It no longer casts or dereferences decompressionOutputRefCon.
3. VTDecompressionOutputCallbackRecord is initialized with a null session refcon. There is therefore no remaining raw decoder pointer in the callback's session-level user data.
4. The existing immediate-submission-error cleanup keeps the AppleFrameRef in a local UniquePtr until VTDecompressionSessionDecodeFrame() returns. On a nonzero return, local destruction releases the decoder reference; Apple documents that this error path does not invoke the callback. On success, ownership transfers to the callback context. This also handles a synchronous callback: calling release() on the already-consumed local owner only clears the local pointer and does not dereference it.
5. ProcessShutdown() sets mIsFlushing before invalidating the session, so a callback that arrives during teardown keeps the decoder alive but does not publish a frame.

### Lifetime and cycle analysis

The decoder owns the VideoToolbox session, but the session callback record contains a null refcon. VideoToolbox receives the per-frame context only as an opaque pointer; that pointer does not itself increment the C++ RefPtr count. The resulting ownership graph therefore has no C++ strong-reference cycle: the accepted frame context holds the decoder until the callback adopts and destroys that context.

A callback's call to OutputFrame(image, *frameRef) copies the frame context by value; the copied RefPtr keeps the decoder alive for the full method call, even after the callback's UniquePtr is destroyed. Error callbacks likewise obtain a live decoder before calling OnDecodeError().

This design avoids a blocking wait on the shutdown task queue. A successful VTDecompressionSessionWaitForAsynchronousFrames() remains a documented quiescence barrier, but it is not required for decoder-object lifetime once every accepted frame context owns the decoder. If a platform violated the documented successful-submission callback contract or discarded an accepted frame context without invoking its callback, the context could leak and retain the decoder; that is safer than a use-after-free and should be monitored through platform testing. Do not add a speculative manual release path for such a case because the caller cannot safely know whether a callback is still pending.

### Required verification before accepting the patch

- Apply the complete ordered patch series to the exact pinned Gecko revision.
- Verify the header member is public to the C callback and the constructor initializes it before the timestamp fields.
- Verify the callback does not dereference decompressionOutputRefCon, and session initialization passes nullptr.
- Verify every CreateAppleFrameRef() callsite supplies the strong owner.
- Verify immediate submission errors destroy the local context, while successful synchronous and asynchronous callbacks consume it exactly once.
- Verify shutdown sets mIsFlushing before invalidation.
- Compile the Objective-C++/C++ source for supported iOS targets, then test normal playback, seek, flush, drain, decoder recreation, immediate submission failure, and shutdown with frames in flight on iOS 15/16 devices.

## Current implementation status

The per-frame ownership patch and its exact-source transformation have now been applied successfully by source-overlay CI run #60 (run ID 48470393707, commit 7e84c1c3568fef83f1cf70e9ff26d590c85efa12). The run completed all source-overlay steps, including the callback transformation and source-invariant checks. This is not a C++/Objective-C++ compile and does not establish runtime correctness. No TIPA packaging, device test, or thermal measurement has been performed.


### Follow-up patch hygiene

The callback ownership overlay was refined after static review:

- The callback's now-unused session-refcon parameter is unnamed to avoid an unused-parameter warning.
- The decoder is obtained through RefPtr::get() only after the per-frame context has been adopted and checked.
- The constructor copies the RefPtr into the frame context; no additional move/include dependency is introduced.
- All seven unified-diff hunks were mechanically checked for matching old/new line counts and ordered by source location. This checks patch-file structure only; it does not prove that git apply succeeds against the pinned source.
- The latest patch commit is 67fbc0ba3ebfda38453761ad749df7cfe27734e1. A completed Actions run for this latest patch has not yet been retrieved, so source-overlay application remains unverified.


## Follow-up API-contract verification: dropped-output frames and ownership transfer

The Apple API documentation was checked against the seek-skip path that sets
`kVTDecodeFrame_DoNotOutputFrame`:

- Apple describes this flag as a hint not to return a frame and specifically
  says the callback image for that frame is NULL. It does not document the flag
  as suppressing the output callback.
- The `VTDecompressionSessionDecodeFrame` contract states that an error return
  produces no callback; otherwise the callback supplied at session creation is
  called. The same documentation explains that asynchronous decompression may
  defer the callback until after the decode call returns.
- The Gecko caller constructs a one-sample CMSampleBuffer, so this callsite
  expects one callback for each successful submission.

Sources:
- https://developer.apple.com/documentation/videotoolbox/vtdecodeframeflags/kvtdecodeframe_donotoutputframe
- https://developer.apple.com/documentation/videotoolbox/vtdecompressionsessiondecodeframe%28_%3Asamplebuffer%3Aflags%3Aframerefcon%3Ainfoflagsout%3A%29

Ownership outcome matrix for the current code:

| DecodeFrame outcome | Frame context owner | Expected cleanup |
| --- | --- | --- |
| Immediate nonzero return | Local UniquePtr in ProcessDecode | Local destructor; Apple contract says no callback |
| Successful synchronous callback | Callback UniquePtr; temporary local UniquePtr still holds same address until return | Callback consumes context; caller's release() clears its non-owning local holder |
| Successful asynchronous callback | Local UniquePtr until DecodeFrame returns, then callback context | Callback consumes context later |
| Successful DoNotOutputFrame submission | Callback UniquePtr | Callback receives NULL image and consumes context |
| Callback error status | Callback UniquePtr | Callback obtains strong decoder, calls OnDecodeError, then destroys context |

The successful synchronous case relies on the exact ownership protocol:
the callback adopts the raw pointer once, while the submitting side only
calls `release()` after a successful return. `release()` does not dereference
the pointer. This must still be compile- and runtime-tested on target devices.

## Strengthened source-validator coverage

The source validator now additionally checks that:

- the callback obtains its decoder from `frameRef->decoder.get()`;
- the callback validates the frame context and strong decoder owner;
- the session-level refcon is explicitly unused and no raw decoder cast remains;
- shutdown sets `mIsFlushing` before invalidating the VideoToolbox session.

The validator update is in commit
`2368dfda7902fc924e62455599747ef6ce7c3e37`. A new CI run for that validator
commit has not yet been retrieved. The prior #60 pass therefore does not cover
these newly added checks.

Remaining gates: obtain a fresh source-overlay CI pass; review the exact
post-transform callback and shutdown code; compile the pinned iOS targets;
then exercise synchronous/asynchronous callbacks, dropped-output seek frames,
flush/drain failure, decoder recreation, and shutdown with frames in flight.


## Shutdown barrier implementation and source-overlay verification

The selected per-frame ownership strategy is now combined with a best-effort
documented VideoToolbox completion barrier:

1. `ProcessShutdown()` sets `mIsFlushing = true` before waiting, so completed
   callbacks cannot publish additional frames.
2. While the session is still valid, shutdown calls
   `WaitForAsynchronousFrames()`.
3. If the wait succeeds, all outstanding asynchronous and delayed frames have
   completed before invalidation.
4. If the wait fails, shutdown logs the failure and still invalidates the
   session. It does not manually free any submitted frame context; each
   accepted context retains the decoder until its callback consumes it.

No decoder monitor is held across the wait. The callback path does not need the
decoder task queue to finish: it adopts its frame context, registers the
callback thread, and returns early from `OutputFrame()` while flushing. This
avoids introducing a task-queue/monitor wait cycle in the reviewed path.

Source-overlay CI run #80 completed successfully:

- Run ID: `48474642097`
- Complete ordered patch series applied to the pinned Reynard/Gecko source.
- Callback ownership transform completed.
- Optimized source invariants passed.
- Both Gecko and app `git diff --check` passed.

This is still source-overlay validation only. It is not a C++/Objective-C++
compile, does not prove VideoToolbox runtime behavior, and does not establish
that the wait succeeds on every device. The wait-failure path intentionally
keeps per-frame ownership as the lifetime fallback. No TIPA packaging, device
test, or thermal measurement has been performed.
