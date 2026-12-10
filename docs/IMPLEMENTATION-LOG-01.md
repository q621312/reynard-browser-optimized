# Gecko implementation log 01 — VideoToolbox state semantics

Date: 2026-12-10

Branch: `implementation/gecko-low-resource`

Pinned source remains Firefox `FIREFOX_161_0_1_RELEASE` at
`33d569888c777e03a147c8318550602589eca55d`, embedded by Reynard `0.24.3`.

## Implemented source change

Added
`overrides/patches/dom/media/platforms/apple/AppleVTDecoder.zzz-hardware-state-unknown.patch`.
It is intentionally ordered after Reynard's base `AppleVTDecoder.cpp.patch`
and the existing `AppleVTDecoder.zzz-force-hardware-toggle.patch`.

The patch adds a separate `mHardwareAccelerationStateKnown` atomic:

- It starts false, so iOS 15/16 do not turn an unavailable per-session
  VideoToolbox property into a false software-decoding result.
- It becomes true only after the guarded per-session property query succeeds.
- Decode performance flags emit HardwareDecoding or SoftwareDecoding only
  when the session state is actually known.
- The decoder description reports an explicit unknown state otherwise.
- The existing Boolean decoder API remains unchanged for compatibility.
  The existing iOS 15/16 capability-probe overlay remains responsible for
  avoiding a false-negative codec capability result when that Boolean cannot
  represent unknown.

This is a reporting/capability correctness fix. It does not force hardware
decode, change VideoToolbox output pixel formats, or claim a thermal win.

## Follow-up correction — unknown decode telemetry

After the first full overlay validation passed, a final review found that the
initial applied patch did not yet guard the per-frame
`HardwareDecoding` / `SoftwareDecoding` performance flags. The decoder
description was marked unknown, but `ProcessDecode()` could still classify
the same iOS 15/16 session as software because the legacy Boolean defaults to
false.

The patch has now been extended so those two decode-mode flags are emitted
only when `mHardwareAccelerationStateKnown` is true. Key-frame and codec
flags remain recorded as before. The source validator now checks for this
guard and both mode flags in the staged Gecko source.

This follow-up change is committed but **has not yet passed a fresh overlay
validation**. It is not a runtime or thermal optimization claim; it corrects
diagnostic classification only.

## Validation changes

Added a source-only GitHub Actions workflow, mirrored on the default branch so GitHub can recognize it, to clone the pinned Reynard/Gecko sources, apply the complete overlay stack, and run source invariants without compiling Gecko.

Extended `tools/validate-overrides.sh` to require the new state member,
successful-query assignment, unknown description, and conditional performance
flagging in the applied Gecko source.

## Not yet validated

- The complete patch series has not yet been applied to a fresh Reynard /
  Firefox checkout by CI.
- No C++ compilation has been run for this implementation branch.
- No iOS 15/16 device runtime check has been performed.
- No CPU, GPU, dropped-frame, memory, or thermal comparison has been measured.

## Next implementation gates

1. Run source-only patch-application validation against the exact pinned tree.
2. Audit the iOS IOSurface output configuration and consumer path for safe
   fallback conditions; do not describe it as end-to-end zero-copy without
   runtime evidence.
3. Identify and remove proven duplicate idle/background work without changing
   web timers, active stream networking, background audio, or wake-lock rules.
4. Continue with WebRender, SpiderMonkey, and memory changes only where a
   concrete avoidable cost and safe ownership/lifecycle behavior are shown.
5. Freeze the complete implementation batch before the expensive iOS build.
