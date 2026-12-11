# Gecko Kernel Slim — Clean Restart

## Branch and immutable baseline

- Working branch: `kernel-slim/reader-only-webextensions`
- Clean baseline branch: `kernel-slim/clean-base-e1e38c2`
- Baseline commit: `e1e38c21248a3603e6ee4092fc2dd082e0ef2370`
- Verified successful full build: Run #40, `48238366653` (TIPA uploaded; 114,144,938 bytes)
- Gecko revision: `33d569888c777e03a147c8318550602589eca55d` (`FIREFOX_161_0_1_RELEASE`)
- App/upstream version: Reynard `0.24.3`
- Upstream source: `minh-ton/reynard-browser`, pinned tag `0.24.3`
- Package target: TrollStore TIPA, bundle namespace `com.r2`
- Compatibility targets: iOS 15 and iOS 16; preserve the existing iOS deployment target.

The base commit is the exact commit used by successful full TIPA build Run #40. Its workflow completed Gecko compilation, app archive, TIPA creation, and artifact upload. The build log confirms Gecko revision `33d569888c777e03a147c8318550602589eca55d`, Xcode 26.6, and cache hits for Gecko dependencies and idevice. Commit `6a2d77b298f7013c9349e0edec67ad3c12019f64` is the first background-audio-mixing commit and is not an ancestor of this baseline. Do not cherry-pick the audio patch or later audio-mixing experiments into this branch. Note: Run #192 (`d3c2aa57`) was source-only inventory validation, not a full TIPA compilation; Run #40 is the actual successful build baseline.

## Development rules

1. Keep this branch independent. Do not rewrite or force-push `main`, audio branches, or prior optimization branches.
2. Keep the original audio-session behavior unchanged during the kernel-slim baseline and optimization work. Background music mixing is explicitly out of scope for this branch.
3. Do not delete Gecko modules based on names or assumptions. First generate a dependency/feature inventory from the exact pinned upstream source and trace build targets, runtime references, platform conditionals, and link dependencies.
4. Classify every candidate as:
   - removable at build time with no reachable references;
   - optional feature that can be disabled by a supported build flag;
   - runtime-only feature suitable for a small TrollFools dylib;
   - required/unsafe to remove.
5. Preserve core browser functions: navigation, JavaScript, DOM, networking, TLS/certificates, cookies/storage, the minimal WebExtensions runtime required by built-in Reader View, media playback, hardware video decode, WebRTC/live streams, JIT and process-priority behavior, IPC, graphics/compositing, accessibility, and iOS lifecycle integration.
6. The user does not need third-party add-on installation/management. Reynard's `ReaderModeController` does use the built-in `readerview@mozac.org` WebExtension through `AddonRuntime.ensureBuiltIn` and `AddonPort` messaging, so preserve that minimal runtime path and the WebExtension security/policy core. Remove only external add-on UI/management and extension APIs proven unused by the built-in reader.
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
- First scoped trim: omit Native Messaging from the iOS (`MOZ_WIDGET_TOOLKIT == \"uikit\"`) build by excluding `NativeMessaging.sys.mjs`, `nsINativeMessagingPortal.idl`, and `nsINativeMessagingProxy.idl`; keep it enabled on other platforms.
- Keep required media, networking, JS, DOM, IPC, graphics, JIT, Reader View messaging, and iOS process behavior.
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
- [x] Run #40 confirmed as the successful no-audio TIPA baseline (`e1e38c2`); artifact SHA-256 `d966fb497d24081c5e03818ecff7b8fe5a15b87a0366467ac2f13755c5f6c7d9`.
- [x] Gecko revision pinned and recorded from the successful build.
- [x] First evidence-backed iOS-only trim patch added for Native Messaging (`0001-disable-native-messaging-on-ios.patch`).
- [x] Reader View dependency identified; preserve its built-in WebExtension bridge and core policy/security classes.
- [ ] Validate the Native Messaging trim patch against the exact Gecko source and run source checks.
- [ ] Continue the keep/remove/optional dependency matrix for remaining extension manager modules.
- [ ] Build the first slimmed TIPA and compare its size with Run #40.
