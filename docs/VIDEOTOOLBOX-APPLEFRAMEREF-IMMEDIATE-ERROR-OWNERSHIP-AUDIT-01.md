# VideoToolbox AppleFrameRef Immediate-Error Ownership Audit

Date: 2026-12-10

## Scope

This audit covers the lifetime of the per-input `AppleFrameRef` passed as
`sourceFrameRefCon` to `VTDecompressionSessionDecodeFrame()` in the pinned
Gecko source:

- Repository: `mozilla-firefox/firefox`
- Revision: `33d569888c777e03a147c8318550602589eca55d`
- File: `dom/media/platforms/apple/AppleVTDecoder.cpp`

It does not claim to solve compressed sample-buffer ownership, IOSurface
transport, callback-vs-shutdown synchronization, or decoder performance.

## Original ownership path

Before the overlay, `ProcessDecode()` allocated an `AppleFrameRef` with
`CreateAppleFrameRef(aSample)` and passed the raw pointer directly as
`sourceFrameRefCon`. The static `PlatformCallback()` converted that pointer
to `UniquePtr<AppleFrameRef>`, making the callback the destructor path.

Apple's documented contract for
`VTDecompressionSessionDecodeFrame()` says that when submission returns an
error, the output callback is not called. Therefore the raw pointer allocated
for that failed submission had no callback owner and no local cleanup path.
This is a narrow heap-object leak on immediate submission errors.

## Applied fix

The overlay now creates a local `UniquePtr<AppleFrameRef>` before submission.
It passes `frameRef.get()` to VideoToolbox and transfers ownership only when
the call returns `noErr` by calling `frameRef.release()`.

- Immediate submission error: local `UniquePtr` destroys the frame reference.
- Successful submission with asynchronous callback: ownership is released to
  the callback, which already wraps the refcon in `UniquePtr`.
- Successful submission with synchronous callback: the callback may destroy
  the object before the API returns; the subsequent `release()` only clears
  the local smart pointer and does not dereference or destroy the object.

The successful-return path relies on Apple's documented callback guarantee for
a successful decode submission. The error path relies on the documented
no-callback guarantee for a failed submission.

## Verification

GitHub Actions run:
https://github.com/q621312/reynard-browser-optimized/actions/runs/48450067753

The run completed successfully, including:

1. Cloning Reynard 0.24.3 and initializing the pinned Gecko submodule.
2. Applying the complete Gecko patch series, including
   `zzzz-frame-ref-error-cleanup.patch`.
3. Running `Validate optimized source invariants`.
4. Reporting the applied Gecko patch set.

This was source-overlay application and static invariant validation only. No
iOS build, TIPA packaging, device installation, or thermal measurement was
performed.

## Separate unresolved lifecycle observations

The pinned source's `ProcessFlush()` logs a failure from
`WaitForAsynchronousFrames()` but still clears buffered state, resets
`mIsFlushing`, and resolves the flush promise. The source's
`ProcessDrain()` similarly logs a wait failure and resolves with whatever
is currently in the reorder queue. A failed wait does not establish that all
callbacks have completed; however, changing these paths safely requires a
separate review of the decoder flush/drain contract and recovery semantics.
No speculative fail-closed change is included here.

The pinned `ProcessShutdown()` calls
`VTDecompressionSessionInvalidate()` and then resets the session. The
available API wording describes orderly invalidation but does not, by itself,
establish a precise callback-quiescence guarantee at return. This audit does
not claim a use-after-free or change shutdown ordering without stronger
lifetime evidence.

## Next audit items

- Verify the exact `WaitForAsynchronousFrames()` implementation and the
  caller-level flush/drain recovery contract.
- Review initialization of `VTDecodeInfoFlags infoFlags` and the order in
  which `infoFlags` is inspected relative to the decode call's return status.
- Keep compressed `MediaRawData` / `CMBlockBuffer` backing-memory lifetime
  analysis separate from this `AppleFrameRef` metadata object fix.
