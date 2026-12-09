# Reynard Optimized (Private)

A private, independently maintained optimization layer for Reynard Browser.

## Source baseline

- Upstream: https://github.com/minh-ton/reynard-browser
- Baseline tag: `0.24.3`
- Baseline commit: `7c091b9a7388bf3b7ae4a4809ce53cc02fb6d3d6`
- Validation devices: iPhone 12 mini (iOS 16.2, TrollStore) and iPhone 7 (iOS 15)
- Deployment target: iOS 13.0 (must remain compatible)

## Build strategy

The upstream source is fetched at the pinned tag during CI. This private repository stores only our overlay, patches, validation scripts, and build workflow. This avoids an unsafe partial copy of the large Gecko/Firefox source tree and keeps upstream attribution and licensing intact.

## Priorities

1. Reproduce and diagnose crashes before changing behavior.
2. Preserve Gecko media, background audio, picture-in-picture, and JIT behavior unless a measured regression requires a targeted fix.
3. Reduce avoidable app-side CPU, SQLite, filesystem, image-decoding, and UI work; do not apply speculative timers, polling, or global throttling.
4. Keep one shared implementation for both devices, with conservative low-memory behavior where device capabilities require it.
5. Add a native Screen Awake setting backed by `UIApplication.shared.isIdleTimerDisabled`, default ON, with immediate restoration when switched OFF.
6. Produce a TrollStore `.tipa` artifact with a distinct bundle identifier so it can coexist with existing Reynard installations.

## Status

- [x] Private repository created and permissions verified.
- [x] Upstream 0.24.3 tag and commit verified.
- [x] App and Gecko overlay staging scripts committed.
- [x] Private macOS GitHub Actions workflow for TrollStore TIPA committed.
- [x] Candidate mitigation committed: make Gecko process-priority registration asynchronous (JIT untouched).
- [x] Background flush coalescing refined: skip the duplicate flush only after awaited session + tab-store persistence completes; otherwise keep the fallback flush.
- [x] Background activity audit documented: no repeating app-side Timer/DispatchSourceTimer polling found in inspected sources.
- [ ] Build and validate the mitigation on iPhone 12 mini; root cause remains unconfirmed.
- [x] Screen Awake source patch committed (default ON; immediate OFF; lifecycle reapply/reset).
- [x] Donation/sponsorship UI removed from homepage recommendations and About settings.
- [x] Candidate JIT attach/watchdog race mitigation added: 15-second preflight window, tokenized single-winner completion, and PID/timing/error diagnostics; pending clean apply/build/device validation.
- [ ] Compile and validate Screen Awake on iPhone 12 mini.
- [x] Added a source-level favicon I/O reduction patch: expiry sweeps are limited to once per 24 hours, and ordinary cache hits no longer write SQLite access timestamps.
- [ ] Validate the favicon patch with a clean apply and build; profile CPU, memory, thermal behavior, and energy on-device before considering further Gecko changes.
- [x] Added a hardware-first VideoToolbox decoder switch with fallback to Gecko's original decoder selection when strict hardware session creation fails.\n- [x] Removed the extra first-output diagnostic hook because it checked an atomic flag on every decoded frame; the pinned Gecko baseline already logs the actual VideoToolbox hardware state once per decoder session.\n- [x] Confirmed the inspected app sources contain no repeating app-side Timer/DispatchSourceTimer polling loop; retain only targeted background flush and favicon I/O reductions.\n- [ ] Clean-apply, build, and validate the hardware switch on iPhone 12 mini; the LiveSDK Canvas player may use a decoder path outside Gecko's VideoToolbox integration.\n- [ ] Run the build workflow and validate the TIPA on iPhone 12 mini.

No claim of stability, lower power use, or successful installation is made until the build and device tests pass.
