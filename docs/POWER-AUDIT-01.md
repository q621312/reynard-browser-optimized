# Background power optimization 01 — coalesced session flush

Base: upstream Reynard 0.24.3.

## Change

The original lifecycle had two state-flush paths during a normal app background transition:

1. `applicationWillResignActive()` starts `persistSessionState()`, which awaits `flushSessionState()` for every active session and flushes pending tab-store writes.
2. `sceneDidEnterBackground` later calls `setApplicationForeground(false)`; each active session's `setActive(false)` also sent a second fire-and-forget `GeckoView:FlushSessionState`.

The optimized patch adds a defaulted `flushOnDeactivation` argument to `GeckoSession.setActive`. Ordinary tab deactivation retains the existing flush behavior. During the app lifecycle transition, the SessionManager skips the second flush only when `isApplicationActive` is already false, which means the awaited `applicationWillResignActive` persistence path has been entered. If a background transition occurs while the app is still marked active, the fallback flush remains enabled.

## Intended effect

Avoid one redundant Gecko state-flush IPC operation per active session on the normal background transition, while retaining the awaited persistence path and per-tab deactivation flushes.

## Safety boundaries

- Does not kill Gecko processes.
- Does not change JIT attachment or detach behavior.
- Does not throttle video, audio, PiP, or network loading.
- Does not remove the explicit state flush used when a user switches away from a tab.
- Does not change tab-store persistence.

## Validation status

The patch's hunk counts and context were checked against the exact 0.24.3 source files. This is not a Swift build, Gecko integration test, or device trace. Before calling it validated, test backgrounding with multiple tabs, rapid foreground/background transitions, force-quit/relaunch restoration, and media/PiP playback on the target device.
