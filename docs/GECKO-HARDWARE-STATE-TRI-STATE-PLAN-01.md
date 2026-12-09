# Gecko hardware-state and capability-probe correction

Date: 2026-12-09

## Confirmed source chain

- App baseline: `minh-ton/reynard-browser` tag `0.24.3`.
- Gecko repository: `mozilla-firefox/firefox`.
- Release tag: `FIREFOX_161_0_1_RELEASE`.
- Resolved Gecko commit: `33d569888c777e03a147c8318550602589eca55d`.
- Reynard's upstream iOS patch: `patches/dom/media/platforms/apple/AppleVTDecoder.cpp.patch`.
- Overlay hardware preference patch: `overrides/patches/dom/media/platforms/apple/AppleVTDecoder.zzz-force-hardware-toggle.patch`.

The pinned Gecko source and Reynard patch were read together. The iOS patch guards the call to `VTSessionCopyProperty(...UsingHardwareAcceleratedVideoDecoder...)` with iOS 17 availability. On iOS 15/16, the `AppleVTDecoder` Boolean therefore remains at its default false value because the query is skipped.

## Root cause

`AppleDecoderModule::CanCreateHWDecoder()` first checks `VTIsHardwareDecodeSupported()`, then creates a real VideoToolbox session to verify capability. It finally calls `AppleVTDecoder::IsHardwareAccelerated()` and uses the Boolean result to decide whether hardware decoding is supported.

On iOS 15/16, the actual-session property is unavailable to this patch and the Boolean false value means **unknown**, not confirmed software decoding. Using it as a negative codec-capability result can therefore falsely reject HEVC hardware capability.

This does not prove that a normal playback session is software-decoded. The iOS 15/16 decoder specification returns null, leaving VideoToolbox's default decoder selection policy in control.

## Implemented correction

New overlay patch:

`overrides/patches/dom/media/platforms/apple/AppleDecoderModule.zzz-ios15-hardware-capability-unknown.patch`

In the iOS-only capability probe, if all of the following are true:
1. `VTIsHardwareDecodeSupported(codec)` succeeded;
2. VideoToolbox successfully created the dummy session;
3. iOS is below 17, where the per-session hardware property is not queried;

then the probe retains the VideoToolbox codec-capability result instead of treating the unqueried Boolean as a negative.

On iOS 17+, the existing per-session property remains authoritative. If the query confirms software or fails in a way represented by the existing false result, the existing negative path remains.

This is deliberately a **capability-probe correction**, not a claim that the active decoder session is confirmed hardware. It does not alter normal playback decoder selection, force hardware on older iOS, add polling, or change per-frame work.

## Why this pass does not add a public tri-state API

The generic `MediaDataDecoder::IsHardwareAccelerated()` interface is Boolean and its result is propagated through remote decoder IPC and media-reader reporting. Introducing a tri-state only in `AppleVTDecoder` would not preserve Unknown end-to-end; it would be collapsed back to Boolean by existing consumers.

A complete end-to-end tri-state API would require coordinated changes to the generic decoder interface, remote decoder IPC structures, serialization, reporting, and all relevant consumers. That is substantially broader than fixing the concrete false-negative in the codec capability probe. Do not make that broad change without a separate compatibility audit.

For now:
- The codec capability probe no longer treats the unavailable iOS 15/16 property as a negative.
- The generic runtime Boolean reporting limitation remains documented and must not be interpreted as definitive proof of software decode on iOS 15/16.
- A later full tri-state migration requires a separate cross-process design and tests.

## Validation gates

- Apply the new patch after Reynard's existing `AppleDecoderModule.cpp.patch` and `AppleVTDecoder.cpp.patch`.
- Confirm the patch applies to the exact pinned Gecko commit.
- Build with the iOS 15 and iOS 16 deployment targets.
- Verify H.264 behavior is unchanged.
- Verify HEVC capability is retained on iOS 15/16 when VideoToolbox reports codec support and session creation succeeds.
- Verify a genuine unsupported codec/session remains rejected.
- Verify iOS 17+ still uses the actual session property result.
- Verify the LiveSDK Canvas/FLV path separately; this native VideoToolbox capability patch does not force custom JavaScript/WASM decoders to use hardware.

## Current status

The C++ overlay patch and a validator assertion have been committed to the audit branch. Patch application, compilation, and device behavior have **not** yet been verified. No thermal improvement is claimed.
