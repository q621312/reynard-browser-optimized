# Hardware video decoding switch and low-overhead diagnostics

## Target

Reynard 0.24.3 / Gecko FIREFOX_161_0_1_RELEASE; intended for iPhone 12 mini / iOS 16.2 and the `com.r2` TrollStore build.

## Switch behavior

- Adds a General Settings switch named **Force Hardware Video Decoding**.
- Defaults to ON, matching the requested hardware-first test.
- When ON, Gecko's Apple VideoToolbox decoder requests hardware decoding with Apple's strict hardware-decoder requirement.
- If strict hardware decoder session creation fails, Gecko retries using its original decoder-selection policy.
- When OFF, Gecko uses the original `CanUseHardwareVideoDecoding()` policy.
- Gecko already queries VideoToolbox's actual `UsingHardwareAcceleratedVideoDecoder` property once when each decoder session is initialized and logs whether hardware acceleration is in use. The switch also logs the requested policy once per decoder session.

## Scope limitation

The switch affects Gecko's native Apple VideoToolbox decoder path. It does not force WebCodecs, WASM decoders, or third-party JavaScript FLV decoders to use hardware. The inspected LiveSDK Canvas player may bypass this path if it decodes compressed video inside WASM or another custom decoder.

A setting change applies to subsequently created decoder sessions. Reload the page or restart playback before comparing ON and OFF.

## Diagnostics policy

The previous first-output diagnostic patch was removed. It performed an atomic check inside `OutputFrame()`, which runs for every decoded frame, even though the log itself occurred only once. The baseline Gecko decoder already reports the actual VideoToolbox hardware state once during decoder initialization, so the extra per-frame check was redundant.

No periodic DOM, Canvas, WebGL, or decoder polling is added. Detailed browser-console probes remain manual, temporary troubleshooting commands rather than background plugin tasks.

## Background/UI work retained

- Keep the existing guarded background session-flush coalescing: skip only a duplicate flush after the awaited persistence path has completed successfully; retain fallback flushing if persistence is pending or fails.
- Keep the existing favicon store I/O reduction: avoid a full expiry sweep on every favicon read and remove the ordinary cache-hit SQLite timestamp write.
- Do not globally throttle JavaScript, media, audio, networking, frame rendering, or foreground UI. UIKit suspends background apps; Gecko's existing session lifecycle handles inactive tabs. Avoid speculative timers or polling because the source audit found no repeating app-side polling loop in the inspected paths.

## Validation required

1. Cleanly apply all app and Gecko patches against the pinned 0.24.3 source.
2. Build the TrollStore TIPA.
3. Confirm the switch appears and persists after relaunch.
4. Test ON and OFF with the same H.264 sample, checking the actual VideoToolbox property log.
5. Repeat on the target LiveSDK Canvas/FLV page and determine whether it reaches Gecko's Apple VideoToolbox decoder.
6. Compare temperature, frame pacing, and stability on-device.

No thermal improvement or successful build is claimed until those tests pass.
