# Gecko Lean Browser Optimization — Execution Plan 01

Date: 2026-12-09

## Product target

Build a lean Gecko-based iOS browser derived from the verified Reynard 0.24.3 base, prioritizing:
- iOS 15 and iOS 16;
- TrollStore installation on arm64 devices;
- older-device compatibility (including iPhone 7 / A10 and iPhone 12 mini / A14 class hardware);
- sustained live-video playback with lower CPU/GPU work, heat and battery use;
- normal browsing behavior, visual quality, frame cadence, audio, JIT and background correctness.

This repository is currently an optimization overlay over Reynard, not yet a standalone browser repository. Do not describe it as a completed independent browser.

## Build policy — mandatory

The full TrollStore build workflow is manual-dispatch only. Source, patch and documentation commits must not trigger expensive builds.

Do not dispatch a full build until all implementation and static-validation gates below are satisfied. A build is not a substitute for source review. A successful build proves compilation/package creation, not lower heat or power use.

## Pinned baselines

- Reynard: `minh-ton/reynard-browser`, tag `0.24.3`, commit `7c091b9a7388bf3b7ae4a4809ce53cc02fb6d3d6`.
- Gecko: `mozilla-firefox/firefox`, tag `FIREFOX_161_0_1_RELEASE`, commit `33d569888c777e03a147c8318550602589eca55d`.
- Preserve upstream fixes, especially the iOS 15–18 RunningBoard/GPU background priority correction.

## Work stages

### Stage 0 — Freeze build automation and inventory

- Keep CI manual-dispatch only.
- Inventory every app-layer and Gecko-layer patch.
- For each patch record: source revision, target path/symbol, purpose, risks, apply check, compile status and device-test status.
- Separate proven improvements from hypotheses and diagnostic-only work.

Exit gate: no push-triggered full builds; patch inventory is complete.

### Stage 1 — Reproduce and classify the live-video workload

Classify the actual page/player path before changing its performance behavior:
- HTMLMediaElement / MSE with Gecko native decoder;
- WebCodecs;
- JavaScript/WASM demux/decode;
- Canvas 2D;
- WebGL texture upload and draw;
- third-party player or remote frame path.

Record stream codec, resolution, frame rate, canvas dimensions, visible size, refresh cadence, dropped frames, CPU/GPU indicators and browser/device/OS. Use opt-in, sampled or aggregated diagnostics only. Never add unconditional per-frame logging to production.

Exit gate: identify the dominant decode, upload and compositing stages with evidence; unknowns remain explicitly marked.

### Stage 2 — Media decode and frame transport

Audit:
- VideoToolbox capability selection and iOS 15/16 availability;
- hardware-state reporting (confirmed hardware / confirmed software / unknown);
- CVPixelBuffer format and IOSurface backing;
- CPU plane copies versus IOSurface/EAGL/WebRender handoff;
- frame queueing, reorder queues, synchronization and dropped frames;
- asynchronous compressed-sample buffer lifetime.

Rules:
- Never infer active hardware decoding solely from codec capability.
- Never force hardware when unsupported; preserve Gecko fallback and blacklist behavior.
- Do not claim zero-copy unless every relevant copy/readback boundary is verified.
- Keep image quality and normal frame cadence.

Exit gate: each accepted change has a demonstrated source-level issue and safe fallback.

### Stage 3 — Canvas, WebGL and WebRender

Audit:
- Canvas/OffscreenCanvas/VideoFrame source extraction;
- SurfaceDescriptor and shared-surface fast paths;
- CPU GetDataSurface/readback and pixel-format conversion fallbacks;
- WebGL texture allocation/reuse and tex(Sub)Image upload paths;
- WebRender transaction invalidation, external-image updates and compositor wakeups;
- EAGL/IOSurface interoperability and any glReadPixels/readback path.

Do not assume every canvas player uses the same upload path. Do not cap frame rate or disable GPU acceleration as a generic fix.

Exit gate: map the observed player path to actual fast/fallback branches and only then select targeted optimizations.

### Stage 4 — JavaScript, timers and background activity

Audit:
- SpiderMonkey JIT execution and tiering;
- GC/CC trigger frequency, incremental slices and background sweeping;
- DOM timeout budget/throttling and worker scheduling;
- requestAnimationFrame, requestVideoFrameCallback and task/event-loop wakeups;
- background tab activity, audio-playing exceptions, media and PiP behavior.

Rules:
- Preserve JIT by default.
- Do not suspend page scripts/media indiscriminately.
- Do not add polling loops or global CPU throttles.
- Benchmark A10 and A14 class devices separately.

Exit gate: prove unnecessary work and ensure media/audio/PiP and page correctness are retained.

### Stage 5 — App lifecycle, process scheduling and power policy

Audit:
- UIKit lifecycle observer registration/removal and duplicate notifications;
- RunningBoard assertion ordering and GPU process access;
- thermal-state and low-power notifications;
- memory-pressure forwarding and GPU cache release frequency;
- wake-lock/screen-awake preference consistency;
- background session persistence and redundant IPC;
- audio session category/options across activation, capture and route changes.

Preserve the upstream iOS 15–18 background GPU priority fix. Avoid replacing targeted scheduling with generic background throttling.

Exit gate: lifecycle transitions, background music, web audio, calls, PiP and relaunch persistence remain correct.

### Stage 6 — Memory, caches and networking

Audit:
- content/GPU process RSS and growth by tab count;
- decoded image/video surfaces, fonts and image caches;
- cache budgets by device memory class;
- memory-pressure handling and release timing;
- DNS/cache reuse, HTTP connection reuse and background retries;
- app-level favicon I/O and session-store work.

Do not reduce cache sizes or alter HTTP/2/HTTP/3 behavior without measured evidence.

Exit gate: bounded memory behavior without repeated reloads, cache thrashing or network regressions.

### Stage 7 — Consolidated implementation and static validation

- Implement only changes supported by source evidence.
- Keep diagnostic-only code behind an explicit opt-in and remove it from release builds unless it is essential and negligible.
- Ensure patch ordering and patch names are deterministic.
- Run exact-revision patch application checks, source validators, diff checks and relevant unit/static tests.
- Review all patches together for conflicts and interactions.
- Update the optimization matrix with every change and its rollback criteria.

Exit gate: all patches apply cleanly to the pinned sources; app and Gecko configuration checks pass; no known unresolved blocker is hidden.

### Stage 8 — One consolidated full build

Only after Stage 7 passes:
1. Manually dispatch the TrollStore build once.
2. Verify the pinned upstream source identities in the run.
3. Verify every patch is applied and validator passes.
4. Build Gecko, idevice support, app archive and TIPA.
5. Verify artifact existence, size and SHA-256.
6. Preserve logs and build commit identifiers.

If a source defect is found, return to implementation and static validation; do not repeatedly launch full builds for partial changes.

### Stage 9 — Device A/B validation

Compare against the known optimized baseline under matched conditions:
- same physical device, iOS version, brightness, network, stream, codec, resolution and frame rate;
- fixed playback duration and ambient conditions;
- CPU/GPU activity where measurable, dropped frames, memory, battery use and thermal state;
- background music + web audio, tab switching, screen lock, background/foreground, PiP and relaunch.

Test iPhone 7 / iOS 15 and iPhone 12 mini / iOS 16.2 separately where available.

A thermal/power improvement is accepted only after repeatable device-side A/B evidence. Compilation alone is not proof.

## Patch status vocabulary

Use only these explicit statuses:
- **Audited** — exact source path and behavior inspected.
- **Proposed** — hypothesis or design, not implemented.
- **Implemented** — patch/code committed.
- **Apply-checked** — patch applies to exact pinned source.
- **Build-verified** — full relevant build passed.
- **Device-verified** — behavior tested on a named device/OS.
- **Measured improvement** — repeatable A/B results recorded.

Never promote a change to a later status without evidence.

## Current known work

- Existing app-layer optimizations: session-flush coalescing, favicon I/O reduction, startup/session restore, screen-awake preference, audio mix option and bundle-ID overlay. These require consolidated interaction review and device validation.
- Existing Gecko overlay: UIKit lifecycle/power/memory handling, process-priority scheduling, VideoToolbox settings and iOS 15/16 capability-probe correction. These require full patch application/build/device validation.
- Native VideoToolbox and IOSurface/WebRender path: source-audited; no end-to-end zero-copy or thermal result claimed.
- Canvas/WebGL upload: source-audited at a preliminary level; actual player path and fast/fallback branch still need confirmation.
- SpiderMonkey, memory/cache and networking: audit incomplete.
- No consolidated final build has been dispatched under this plan.
