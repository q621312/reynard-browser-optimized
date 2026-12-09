# Low-resource Gecko browser: engineering roadmap

Date: 2026-12-09
Repository: q621312/reynard-browser-optimized
Working branch: audit/gecko-deep-optimization

## Product definition

Build a distinct, independently maintained iOS browser based on Reynard 0.24.3 and the pinned Firefox 161.0.1 Gecko source. This is a new browser product and a maintained Gecko optimization layer, not a ground-up rewrite of the web platform engine. Gecko remains responsible for standards-compliant HTML, CSS, JavaScript, networking, media, and rendering.

Primary targets:
- iOS 15 and iOS 16 first; preserve compatibility with older A-series devices.
- TrollStore distribution, with a validated .tipa artifact as the preferred deliverable.
- Minimal idle CPU, wakeups, memory footprint, and background work.
- Low thermal load during ordinary browsing and video playback.
- Preserve web compatibility, responsiveness, accessibility, and stability.

## Non-negotiable preservation rules

Do not remove or regress:
- Existing Reynard UI and browser features.
- Previously validated video thermal optimizations.
- Gecko process-priority work.
- Hardware-decoding preference/toggle and its safe fallback behavior.
- Keep-screen-awake feature and its interaction with Gecko wake locks.
- Favicon/background/UI work reductions.
- Existing video diagnostics until the relevant optimization has been measured; diagnostics must remain opt-in or removable from production hot paths.
- TrollStore packaging, signing, and installation compatibility.

Every optimization must be independently traceable, reversible, and tied to a source-level rationale. Avoid broad changes that merely disable caches, timers, threads, or rendering features.

## Baseline and source pin

- App baseline: Reynard 0.24.3.
- Gecko release: FIREFOX_161_0_1_RELEASE.
- Gecko commit: 33d569888c777e03a147c8318550602589eca55d.
- Keep all Gecko overlays reproducible against this exact source revision until a deliberate upstream rebase is approved.

## Optimization architecture

### A. Media decode and frame transport
1. Audit the complete VideoToolbox path, including capability probing, decoder selection, output pixel formats, CVPixelBuffer/IOSurface ownership, and WebRender import.
2. Keep codec capability, requested decode policy, and actual active-session state semantically separate.
3. Preserve the iOS 15/16 behavior where the per-session hardware-state property is unavailable; Unknown must not be treated as confirmed software.
4. Prefer hardware decode only when the OS/device/codec path supports it. Always retain a safe normal-policy fallback.
5. Reduce copies and conversions only where ownership, synchronization, color space, and lifetime are proven correct.
6. Measure H.264 and HEVC separately; do not assume Canvas/FLV JavaScript/WASM playback uses the native VideoToolbox path.

### B. Idle and background scheduling
1. Inventory timers, polling loops, observers, dispatch sources, periodic tasks, and background workers.
2. Remove duplicate work before changing scheduling policy.
3. Suspend or coalesce work only when its result is not user-visible and no web-platform timing contract is violated.
4. Avoid per-frame logging, polling, and diagnostic instrumentation in release hot paths.
5. Keep audio playback, media session behavior, downloads, and wake-lock semantics correct.

### C. Rendering and GPU
1. Profile WebRender invalidation, layer lifetime, texture allocation, and compositor wakeups.
2. Avoid unnecessary invalidation and repeated rasterization.
3. Reuse compatible surfaces where safe; do not retain large surfaces indefinitely to save allocations.
4. Preserve smooth scrolling, video presentation, color correctness, and WebGL/canvas behavior.

### D. JavaScript and memory
1. Profile SpiderMonkey GC/CC frequency, heap growth, compartment retention, and background activity.
2. Prefer reducing avoidable allocations and retaining roots over simply forcing more frequent collection.
3. Tune cache limits in response to device memory class and memory-pressure signals.
4. Release reconstructible resources under pressure while avoiding reload churn and repeated decoding.
5. Do not change JS semantics, timer behavior, or JIT policy without measured evidence.

### E. Native app shell
1. Audit startup and tab lifecycle for duplicate Gecko initialization and unnecessary services.
2. Reduce UI refresh and favicon work when values have not changed.
3. Keep view updates event-driven and coalesced.
4. Ensure optional features are dormant when disabled and do not create permanent polling work.

## Measurement and acceptance criteria

Every performance change must state:
- Expected subsystem and mechanism.
- Expected CPU, memory, wakeup, GPU, or thermal effect.
- Compatibility and regression risks.
- How the effect will be measured.
- How the change can be reverted.

Use repeatable scenarios on the same device and OS:
- Cold launch and warm launch.
- Idle on a blank page and idle on a complex page.
- One tab versus multiple inactive tabs.
- Scrolling and ordinary browsing.
- H.264 and HEVC video playback.
- Live video / Canvas playback as a separate workload.
- Background audio and screen-lock behavior.
- Memory pressure and tab restoration.

Compare CPU time, resident memory, wakeups, frame drops, energy/thermal behavior, and functional correctness. Do not claim an improvement from source inspection alone.

## Implementation order and build freeze

1. Finish source and patch inventory; verify every existing overlay against the pinned Gecko source.
2. Fix patch ordering, idempotence, and validation so the entire overlay set can be applied reproducibly.
3. Complete the VideoToolbox capability-state correction and audit the existing hardware preference patch for iOS 15/16 availability and fallback correctness.
4. Complete IOSurface/WebRender ownership and copy-path audit.
5. Complete idle/background scheduling audit and remove duplicate work.
6. Complete WebRender, SpiderMonkey, memory, and native-shell audits.
7. Consolidate the full implementation batch and run static validation, patch-application validation, and source-level regression checks.
8. Only after the planned modifications are complete, run the full iOS 15 and iOS 16 build matrix.
9. Then perform device validation and thermal/resource comparisons before publishing a .tipa.

Do not start an expensive build after each small patch. Compilation is deliberately held until the planned source changes are complete, except for a narrowly justified compile check needed to resolve a proven API/ABI uncertainty.

## Current status at roadmap creation

- This document records the agreed product direction and implementation gates.
- The iOS 15/16 VideoToolbox capability-probe correction exists as an overlay patch, but patch application, compilation, and device behavior remain unverified.
- The hardware decode preference overlay exists and retains an iOS 17 availability guard plus a normal-policy fallback. Its full end-to-end behavior remains unverified.
- The latest audit notes describe a tri-state design issue; do not introduce a local enum that is silently collapsed by Gecko's Boolean decoder interface or remote IPC.
- No Gecko C++ build or device validation is claimed complete by this roadmap.
- Build runs must not be triggered while the repository's Actions usage/billing blocker remains unresolved.
