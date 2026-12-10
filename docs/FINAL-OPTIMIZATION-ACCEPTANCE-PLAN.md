# Final Optimization and Release Acceptance Plan

This branch is a development candidate, not a release candidate. Do not trigger a TIPA build until every source gate below has been implemented and validated.

## Release blockers

### A. Audio coexistence and background scheduling
- Web audio/video playback must coexist with audio from another app where iOS audio-session policy permits it.
- Entering the browser background must not introduce avoidable CPU contention, audio callback starvation, priority inversions, synchronous I/O, or repeated session flushes that cause another app's audio to stutter.
- Audio-session ownership must be balanced across playback, capture, interruption, route changes, failures, stop, and destruction.
- Validate the actual category/options/mode selected by the complete active-stream set. Do not claim coexistence from lifecycle ownership alone.
- Add deterministic source-level tests for all ownership and rollback paths; document the required device regression matrix.

### B. Gecko footprint reduction
- Inventory build targets, compiled components, runtime services, observers, timers, caches, and background workers.
- Remove or compile out only components proven unnecessary for this browser's supported feature set.
- Preserve web compatibility and all retained Reynard features.
- Every removal requires dependency review and an explicit regression test.

### C. Memory
- Audit tab lifecycle, image/video frame ownership, decoded-frame queues, texture lifetime, caches, IPC buffers, and process count.
- Bound queues and caches based on measured reuse and allocation costs; do not trade lower idle cache size for uncontrolled allocation churn.
- Handle iOS memory-pressure notifications with safe, observable reclamation.

### D. Video/rendering and thermal load
- Trace the iOS 15/16 VideoToolbox path from CVPixelBuffer through Gecko image storage, ImageBridge/TextureClient, and compositor upload.
- Quantify copies, conversions, allocations, queue depth, and GPU uploads before changing ownership or attempting zero-copy.
- Do not use IOSurface zero-copy unless producer/consumer lifetime and per-frame release are proven safe.
- Add backpressure when downstream presentation cannot keep up.

### E. Power and background behavior
- Audit timers, animation, network activity, media decode, process scheduling, storage writes, and wakeups in foreground/background.
- Use lifecycle-aware suspension/throttling that does not break media playback, audio coexistence, downloads, or page semantics.
- Thermal and Low Power Mode policies must be bounded, reversible, and API-compatible with iOS 15/16.

## Mandatory validation before the one release build
1. All patch application and static invariants pass on the pinned upstream revisions.
2. iOS 15 and iOS 16 API/availability and arm64/TrollStore packaging audits pass.
3. Unit/source tests cover audio ownership, interruptions, route changes, failure rollback, decoder ownership, and memory-pressure behavior.
4. A feature-retention checklist passes for every existing Reynard customization.
5. A performance test plan records baseline and candidate CPU, resident memory, GPU/frame behavior, energy/thermal behavior, and background audio continuity on representative devices.
6. No claim of low memory, low heat, low power, or glitch-free coexistence is made until device measurements confirm it.

## Build policy
- Ordinary pushes may run source validation only.
- The TIPA build is a single release-candidate action and must be explicitly requested only after all gates above are signed off.
- Intermediate implementation commits must not contain the [build-tipa] trigger.
