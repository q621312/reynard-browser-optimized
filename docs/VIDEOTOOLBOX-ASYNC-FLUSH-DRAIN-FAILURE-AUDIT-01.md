# VideoToolbox Asynchronous Flush/Drain Failure Audit

Date: 2026-12-10

## Scope

This audit covers failure handling around
`VTDecompressionSessionWaitForAsynchronousFrames()` in the pinned Gecko
revision:

- Repository: `mozilla-firefox/firefox`
- Revision: `33d569888c777e03a147c8318550602589eca55d`
- Decoder: `dom/media/platforms/apple/AppleVTDecoder.cpp`
- Caller recovery: `dom/media/MediaFormatReader.cpp`

It does not claim that VideoToolbox callback lifetime during shutdown is fully
proven or fixed.

## Findings in the pinned source

### Flush

`AppleVTDecoder::ProcessFlush()` runs on the decoder task queue. It calls
`WaitForAsynchronousFrames()`. Before this overlay, a wait failure was only
logged; the method then rejected the pending decode promise as canceled,
cleared the reorder queue, reset `mIsFlushing` to false, and resolved the
flush promise.

That success result was unsafe: a failed wait does not establish that all
asynchronous output callbacks have completed. Resetting the output-suppression
state and advertising a successful flush could permit late output to cross
the flush boundary.

### Drain

Before this overlay, `ProcessDrain()` likewise logged a wait failure and
returned the currently buffered reorder queue as if drain had completed.
That can report an incomplete result.

### Threading and output suppression

The pinned header declares `mIsFlushing` as `Atomic<bool>`, and documents
that it is set from the reader/decode thread. Therefore setting it on the
decoder task queue in the Drain failure branch does not introduce a plain
non-atomic data race.

The output path checks this flag and drops decoded output while flushing.
The failure branches keep or set output suppression enabled so that late
callbacks do not publish frames into a failed flush/drain sequence.

### MediaFormatReader recovery contract

The pinned `MediaFormatReader.cpp` handles a rejected decoder Flush by
clearing its own flushing state and notifying the reader of the error. A
rejected Drain similarly completes the drain request and notifies the reader
of the error.

The reader has an explicit `NS_ERROR_DOM_MEDIA_NEED_NEW_DECODER` path:
it calls `ShutdownDecoder(aTrack)` and proceeds through its normal decoder
recreation/update flow. A generic `NS_ERROR_DOM_MEDIA_DECODE_ERR` does not
guarantee that same behavior for every software-decoder recovery case.

For this reason, the overlay uses
`NS_ERROR_DOM_MEDIA_NEED_NEW_DECODER` for both wait failures. This makes the
recovery intent explicit and avoids attempting to reuse a decoder whose
asynchronous state could not be established.

## Overlay behavior

File:
`overrides/patches/dom/media/platforms/apple/zzzzz-flush-drain-wait-failure.patch`

- Flush wait failure: keep `mIsFlushing` asserted, reject any pending decode
  promise, and reject the Flush promise with
  `NS_ERROR_DOM_MEDIA_NEED_NEW_DECODER`.
- Drain wait failure: assert `mIsFlushing`, reject any pending decode
  promise, and reject the Drain promise with
  `NS_ERROR_DOM_MEDIA_NEED_NEW_DECODER`.
- Neither failure path clears buffered state and reports a successful
  Flush/Drain.

## Shutdown boundary still requiring separate evidence

`ProcessShutdown()` calls `VTDecompressionSessionInvalidate()` and resets
the session. The public API wording available for this audit does not provide
a sufficiently precise guarantee that invalidation returning means every
previously submitted callback has completed. The current overlay suppresses
late frame publication but does not claim to prove callback quiescence or
eliminate every possible decoder-object lifetime concern.

Do not add an unconditional wait to Shutdown without separately analyzing
shutdown responsiveness, possible blocking, and the platform API's behavior
after a prior wait failure.

## Verification status

The preceding patch revision passed source-overlay application and static
validation in GitHub Actions run
https://github.com/q621312/reynard-browser-optimized/actions/runs/48453188452

That run predates the change from `DECODE_ERR` to
`NEED_NEW_DECODER`. The latest revision must pass the overlay workflow again.

This audit does not represent a Gecko build, Xcode build, TIPA packaging,
device installation, playback test, or thermal/battery measurement.
