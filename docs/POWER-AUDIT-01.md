# Background power optimization 01 — safe session-flush coalescing

Base: upstream Reynard 0.24.3.

## Change

The original lifecycle has two state-flush paths during a normal app background transition:

1. `applicationWillResignActive()` starts `persistSessionState()`, which awaits `flushSessionState()` for every session requested active and flushes pending tab-store writes.
2. `sceneDidEnterBackground` later calls `setApplicationForeground(false)`; each active session's `setActive(false)` also sends a second fire-and-forget `GeckoView:FlushSessionState`.

The optimized patch adds a defaulted `flushOnDeactivation` argument to `GeckoSession.setActive`. Ordinary tab deactivation retains the original flush behavior.

For app backgrounding, the second flush is skipped **only after** the awaited persistence task has successfully flushed every captured open session and pending tab-store writes. If the async persistence has not finished by the time the scene backgrounds, the deactivation fallback flush remains enabled. If persistence fails, the fallback also remains enabled.

The completion flag resets when the app becomes active or starts a new resign-active cycle.

## Intended effect

Avoid one redundant Gecko state-flush IPC operation per active session on the normal background transition when the awaited persistence path has already completed. This reduces unnecessary IPC and Gecko-side work without weakening the fallback when persistence is still pending or failed.

## Additional audit findings

- No repeating `Timer.scheduledTimer` or `DispatchSourceTimer` loop was found in the inspected app sources.
- The 180-second `Task.sleep` in `SessionManager` is a cancellable, one-shot form-data priority hint timeout, not polling.
- The five-second `Task.sleep` in `UniversalLinkManager` is a one-shot timeout, not polling.
- Favicon retrieval is demand-driven and uses a utility-priority task; no periodic favicon polling was found.
- Background tab lifecycle already sends Gecko's inactive state. The optimization does not kill Gecko processes or throttle page JavaScript/media.

## Safety boundaries

- Does not kill Gecko processes.
- Does not change JIT attachment or detach behavior.
- Does not throttle video, audio, PiP, JavaScript, or network loading.
- Does not remove the explicit state flush used when a user switches away from a tab.
- Does not change tab-store persistence.

## Validation status

The patch context was checked against the exact 0.24.3 source files. This is not a Swift build, Gecko integration test, energy measurement, or device trace. Before calling it validated, test backgrounding with multiple tabs, rapid foreground/background transitions, force-quit/relaunch restoration, and media/PiP playback on the target device.


## Gecko DevTools/IPDL dependency correction

Firefox's `PContent.ipdl` unconditionally includes `PHeapSnapshotTempFileHelper.ipdl` from `devtools/shared/heapsnapshot`. Selecting `MOZ_DEVTOOLS=none` removes the directory that provides this protocol and causes the IPDL export step to fail before Gecko compilation can proceed. This is a known Gecko build-configuration limitation; the protocol cannot simply be dropped while `PContent.ipdl` still references it.

The supported minimal configuration is `MOZ_DEVTOOLS=server`: it keeps the required DevTools server/shared/platform/startup build graph and the heap-snapshot IPC definition, while excluding the DevTools client (which is only included for `MOZ_DEVTOOLS=all`). Reynard's app-side remote-debugging settings, activation path, and implementation entry points remain removed. This is not a claim that every DevTools server source file is absent from the Gecko binary; those server-side sources remain compiled as a dependency of the supported Gecko configuration.

Validation explicitly checks the `PContent.ipdl` include, the heap-snapshot IPDL file, the shared build-graph entry, the server-only mode, and that the DevTools client remains gated behind `all`. This is source/build-graph validation only, not a Gecko compile or device test.


## Deferred experimental cubeb audio-session rewrite

The experimental `apply-audio-session-lifecycle.py` transformation is deliberately not applied by either the validation or TIPA build workflow. The source-only lifecycle validator exposed a substantial implementation/validator mismatch: the transformation references lock-aware reinitialization and per-stream route callback paths that it does not actually generate, while its stop/close transformations also fail their own ownership invariants. Silencing or weakening those checks would risk shipping an unverified audio lifecycle change. The build therefore retains the pinned Gecko/Reynard cubeb implementation unchanged. This preserves the upstream audio-session behavior and avoids introducing an uncompiled rewrite that could regress background audio. The experimental generator and validator remain in the repository for later completion, but are dormant and are explicitly checked to remain absent from both workflows. This is a safety deferral, not a claim that the experimental rewrite passed validation.
