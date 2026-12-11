# Gecko Kernel Slim — Clean Restart

## Branch and immutable baseline

- Branch: `kernel-slim/clean-base-e1e38c2`
- Base commit: `e1e38c21248a3603e6ee4092fc2dd082e0ef2370`
- App/upstream version: Reynard `0.24.3`
- Upstream source: `minh-ton/reynard-browser`, pinned tag `0.24.3`
- Package target: TrollStore TIPA, bundle namespace `com.r2`
- Compatibility targets: iOS 15 and iOS 16; preserve the existing iOS deployment target.

The base commit is the last verified clean build before the background-audio-mixing experiment. Commit `6a2d77b298f7013c9349e0edec67ad3c12019f64` is the first audio-mixing commit and is not an ancestor of this branch. Do not cherry-pick the audio patch, audio-session experiments, or later experimental audio commits into this branch.

## Development rules

1. Keep this branch independent. Do not rewrite or force-push `main`, audio branches, or prior optimization branches.
2. Keep the original audio-session behavior unchanged during the kernel-slim baseline and optimization work. Background music mixing is explicitly out of scope for this branch.
3. Do not delete Gecko modules based on names or assumptions. First generate a dependency/feature inventory from the exact pinned upstream source and trace build targets, runtime references, platform conditionals, and link dependencies.
4. Classify every candidate as:
   - removable at build time with no reachable references;
   - optional feature that can be disabled by a supported build flag;
   - runtime-only feature suitable for a small TrollFools dylib;
   - required/unsafe to remove.
5. Preserve core browser functions: navigation, JavaScript, DOM, networking, TLS/certificates, cookies/storage, WebExtensions only if actually required by current app configuration, media playback, hardware video decode, WebRTC/live streams, JIT and process-priority behavior, IPC, graphics/compositing, accessibility, and iOS lifecycle integration.
6. The user does not need browser add-on/extension features. Audit whether Gecko WebExtensions and app extension UI can be excluded safely, but do not remove generic browser engine APIs that the app or upstream build still references.
7. Do not use global CPU throttling, arbitrary timer suppression, unsafe method swizzling, or unload already-loaded native Gecko modules.
8. Keep source-level size reduction and runtime tuning separate. A TrollFools dylib may control only verified runtime-safe settings; it cannot remove code already linked into Gecko.
9. Every optimization must have a measurable hypothesis and before/after evidence: binary/package size, cold start, resident memory, CPU, thermal behavior, video playback, live-stream stability, and background/foreground transitions.
10. Build and test after each coherent batch. Never report success from a queued workflow; require completed successful Actions and inspect the TIPA artifact.

## Phases

### Phase 0 — Clean baseline reproduction
- Verify the branch starts exactly at the clean base commit.
- Build the unmodified 0.24.3 overlay and retain the TIPA as the comparison baseline.
- Confirm the audio-mixing patch is absent from the staged upstream source.

### Phase 1 — Gecko dependency and feature audit
- Pin and record the exact Firefox/Gecko revision selected by `update-gecko.sh`.
- Export configured mozconfig, configure options, build targets, linked libraries, generated component registries, and feature flags.
- Trace the app's direct Gecko/XPCOM/GeckoView API usage and runtime feature entry points.
- Produce a keep/remove/optional matrix with evidence for every proposed removal.

### Phase 2 — Build-time kernel slimming
- Remove only proven-unreferenced optional components or disable supported optional build features.
- Keep required media, networking, JS, DOM, IPC, graphics, JIT, and iOS process behavior.
- Measure Gecko binary and TIPA size changes.

### Phase 3 — Runtime optimizer plugin
- Develop a separate minimal TrollFools-compatible dylib only for safe runtime controls that cannot be expressed as build flags.
- Add opt-in diagnostics and a fail-open path; do not make the plugin a dependency for browser startup.
- Keep audio-session behavior untouched.

### Phase 4 — Full validation and release candidate
- Run clean source validation and complete arm64 iOS build.
- Inspect artifact, architecture, bundle identifiers, entitlements, and packaging.
- Validate browser startup, navigation, JS-heavy sites, video/live streams, hardware decoding, JIT, tab lifecycle, memory, and thermal behavior on supported devices.

## Current status

- [x] New isolated branch created from the clean pre-audio commit.
- [x] First audio-mixing commit verified to be a direct child of the clean base.
- [ ] Baseline TIPA rebuild on the new branch.
- [ ] Gecko revision and build-configuration inventory.
- [ ] Dependency/feature matrix.
- [ ] First evidence-backed kernel-slim patch.
