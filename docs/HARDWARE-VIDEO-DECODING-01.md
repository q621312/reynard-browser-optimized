# Hardware video decoding switch and low-overhead diagnostics

## Target

Reynard 0.24.3 / Gecko `FIREFOX_161_0_1_RELEASE`; intended for iPhone 7 / iOS 15 and iPhone 12 mini / iOS 16.2, using the `com.r2` TrollStore build.

## Switch behavior

- Adds a General Settings switch named **Force Hardware Video Decoding**.
- Defaults to ON for the hardware-first experiment.
- On OS versions where Apple's strict hardware requirement key is available, ON requests hardware decoding.
- If strict hardware session creation fails, Gecko retries with its normal decoder-selection policy.
- On iOS 15/16, the strict-require key is unavailable and the implementation returns no strict decoder specification. VideoToolbox therefore retains its default selection policy; this is **not** proof that hardware decoding is disabled or enabled.
- OFF uses Gecko's normal `CanUseHardwareVideoDecoding()` policy.

A setting change applies to subsequently created decoder sessions. Reload the page or restart playback before comparing ON and OFF.

## Hardware-state reporting: important OS distinction

Gecko's `mIsHardwareAccelerated` field is a Boolean, but the underlying evidence is not always Boolean.

- On OS versions where `VTSessionCopyProperty(...UsingHardwareAcceleratedVideoDecoder...)` is available and the query succeeds, the session can be classified as hardware or software according to the returned property.
- On iOS 15/16, the availability guard skips that query. The default false field value is **unknown**, not confirmed software decoding.
- A failed property query is also unknown; it must not be silently converted into software.
- Codec capability, requested decoder policy, and actual per-session hardware selection are separate facts.

Consequently, any telemetry, performance flags, or capability probe that interprets `mIsHardwareAccelerated == false` as confirmed software is unsafe on iOS 15/16. In particular, HEVC capability probing must not reject hardware support solely because the session property cannot be queried on those OS versions.

The codec capability probe now has a targeted iOS 15/16 correction: when `VTIsHardwareDecodeSupported()` succeeds and VideoToolbox successfully creates the probe session, the unavailable per-session property is no longer treated as a negative capability result. This does not establish the active session's actual hardware state. A complete tri-state runtime-reporting API would require a separate cross-process interface migration; do not implement a local enum that is silently collapsed by existing Boolean IPC consumers.

## Scope limitation

The switch affects Gecko's native Apple VideoToolbox decoder path. It does not force WebCodecs, WASM decoders, or third-party JavaScript FLV decoders to use hardware. A Canvas-based live player may bypass this path entirely.

The setting cannot by itself establish that a particular live stream uses VideoToolbox. Identify the page's actual decode path before attributing heat to the native decoder.

## Diagnostics policy

No periodic DOM, Canvas, WebGL, or decoder polling is added. No per-frame logging is added to production playback. Diagnostics should be opt-in, sampled, and performed at decoder/session initialization or through a user-invoked page probe.

## Current code change

The new overlay patch `AppleDecoderModule.zzz-ios15-hardware-capability-unknown.patch` corrects the old-OS capability false-negative. The patch hunk was checked against the exact pinned Gecko source excerpt. Full patch application, CI compilation, and device validation remain pending.

## Validation required

1. Apply all app and Gecko patches cleanly against the pinned source.
2. Build the TrollStore TIPA.
3. Confirm the switch appears and persists after relaunch.
4. Test ON and OFF with the same native H.264 and HEVC samples.
5. On iOS 15/16, verify that unknown is not counted as software and that capability probing does not produce false negatives.
6. Test the target Canvas/FLV live page separately to establish whether it reaches Gecko's Apple VideoToolbox decoder.
7. Compare temperature, frame pacing, dropped frames, and stability on-device under matched conditions.

A successful CI build proves compilation only. No thermal improvement or actual hardware selection is claimed until the corresponding device tests pass.
