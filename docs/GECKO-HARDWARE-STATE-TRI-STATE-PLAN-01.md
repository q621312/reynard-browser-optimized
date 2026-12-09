# Gecko hardware-state tri-state implementation gate

Date: 2026-12-09

## Why this gate exists

The current iOS implementation stores actual VideoToolbox hardware selection in a Boolean `mIsHardwareAccelerated`. The session-property query is guarded by iOS availability. On iOS 15/16, the query is skipped and the field's default false value is not evidence of software decoding.

The existing overlay also has an iOS 17 availability guard around strict hardware decoder selection. That guard must remain. Removing it or unconditionally supplying the strict-require key risks runtime/API compatibility and can make session creation fail.

## Required semantic model

Represent the result as three states:

- `Hardware`: the session property was queried successfully and returned true.
- `Software`: the session property was queried successfully and returned false.
- `Unknown`: the property is unavailable on this OS, the query failed, or the result could not be interpreted.

Do not collapse Unknown into Software.

Keep these separate:
1. Requested policy (normal / prefer hardware / require hardware where supported).
2. Codec capability (supported / unsupported / unknown).
3. Active session result (hardware / software / unknown).

## Call-site changes required before implementation

1. Inspect every read and write of `mIsHardwareAccelerated` in the pinned Gecko commit.
2. Inspect all callers of `AppleVTDecoder::IsHardwareAccelerated()`, especially `AppleDecoderModule::CanCreateHWDecoder()` and performance/telemetry reporting.
3. Update capability probing so an unavailable session-state property cannot be treated as proof that HEVC hardware decoding is unsupported.
4. Keep H.264's existing capability path intact unless a separate source-backed issue is found.
5. Preserve normal VideoToolbox fallback and the current iOS availability guard.
6. Ensure telemetry distinguishes Unknown from confirmed software without adding per-frame work or logging.

## Candidate API shape

The final enum and method names must follow the conventions in the pinned source. Conceptually:

```cpp
enum class HardwareDecodeState : uint8_t {
  Unknown,
  Software,
  Hardware,
};
```

The state should be set once after session creation/property query and read by capability/telemetry call sites. Avoid adding polling or repeated `VTSessionCopyProperty` calls.

If an existing public Boolean API must remain for compatibility, do not silently map Unknown to false at call sites that use the result to reject a decoder. Add a state-aware API and migrate those call sites explicitly.

## Build and test gates

- Apply against Gecko commit `33d569888c777e03a147c8318550602589eca55d`.
- Build for the iOS 15 and iOS 16 deployment targets.
- Verify no unavailable VideoToolbox symbol is referenced on iOS 15/16.
- Exercise H.264 and HEVC native playback.
- Verify the capability probe does not false-negative when session state is Unknown.
- Confirm normal software fallback remains available when hardware is genuinely unavailable.
- Confirm the setting does not alter a JavaScript/WASM/Canvas decoder path.
- Keep per-frame CPU cost unchanged; no per-frame logging.

## Current implementation status

This is an implementation gate, not an engine patch. The source-level audit has identified the semantic bug, but this pass has not yet changed Gecko C++ because the complete pinned source and all call sites must be re-read together before changing a shared decoder-state API. No build or device test has been run for this tri-state change.

The next code commit must include the complete call-site migration and iOS 15/16 compile validation; a documentation-only change is not considered completion.
