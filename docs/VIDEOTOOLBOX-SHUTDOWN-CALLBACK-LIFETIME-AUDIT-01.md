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
