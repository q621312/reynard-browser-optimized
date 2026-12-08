# Crash analysis: 2026-12-07 stackshot

## User reproduction

The user reports that Reynard is sent to the background, another app is used for some time, and returning to Reynard causes severe lag followed by termination.

## Device and termination facts from the uploaded .ips

- Device: iPhone13,1 (iPhone 12 mini)
- OS: iOS 16.2 (20C65)
- Bundle ID: `com.r2`
- Process: `Reynard` (PID 1122)
- Capture: 2026-12-07 18:10:06 +0800
- Report variant: `stackshot`
- Termination: `scene-update watchdog transgression`
- Watchdog allowance: 10.00 seconds
- Visibility/state at termination: Background / Running
- App CPU during sampled interval: 0.081 s; total process CPU 5.990 s
- App resident memory: approximately 207.9 MiB
- System memory pressure flag: false
- The report explicitly says this is a watchdog-triggered termination and is not expected to be well represented in the legacy crash format.

This is not evidence of an ordinary EXC_BAD_ACCESS crash or a direct memory-pressure kill.

## Wait-chain clue

- MainThread (PID 1122) was waiting on `com.apple.extension.global-state-queue`.
- Stackshot turnstile data says MainThread was blocked on thread 44288.
- Thread 44288 belongs to Reynard Helper (PID 1127), and was waiting with background QoS.
- This indicates a cross-process wait involving the app and its Gecko Helper. The stackshot does not symbolicate enough frames to prove which side caused the wait or which request was involved.

## Relevant 0.24.3 source path

The app lifecycle path is:

1. `SceneDelegate.sceneDidEnterBackground`
2. `BrowserWindow.setForeground(false)`
3. `SessionManager.setApplicationForeground(false)`
4. Iterates `sessionsRequestedActive` and calls `GeckoSession.setActive(false)`
5. `GeckoSession.setActive(false)` dispatches `GeckoView:SetActive` and calls `flushSessionState()`.

Separately:

1. `SceneDelegate.sceneWillResignActive`
2. `BrowserWindow.sceneWillResignActive()`
3. `SessionManager.applicationWillResignActive()`
4. Starts a background task and asynchronously awaits each active session's `flushSessionState()`, then flushes tab-store writes.

The foreground path calls `BrowserWindow.sceneDidBecomeActive()`, then `SessionManager.applicationDidBecomeActive()` and `TabManager.applicationDidBecomeActive()`.

## Current hypothesis (not yet proven)

The highest-value investigation target is lifecycle coordination between the UIKit scene callbacks, the main app's session-state flush, and the Gecko Helper process. The user-visible sequence may include a delayed resume after background suspension, while the watchdog report records the process as Background during the actual scene-update timeout.

The source path above includes two session-state flush paths around backgrounding. We must determine whether the dispatcher/Gecko IPC path can stall or accumulate work when the Helper is suspended or transitioning to background, and whether a pending flush or scene-state transition blocks a later activation/update.

## Safe engineering plan

1. Preserve upstream 0.24.3 and its iOS 15-18 RunningBoard/GPU priority fix.
2. Do not remove Gecko Helper, JIT, audio, or background playback code as a speculative fix.
3. Add targeted timing/logging around scene callbacks, `setApplicationForeground`, `setActive`, and both session flush paths.
4. Confirm dispatcher thread/queue requirements and whether lifecycle IPC must be deferred or serialized without blocking UIKit's scene-update path.
5. Reproduce on iOS 16.2 with the same `com.r2` build and collect a second stackshot/crash report.
6. Only then implement the smallest lifecycle fix and compare repeated background/foreground cycles.

## Current conclusion

Root cause remains unconfirmed. The strongest evidence points to a Watchdog timeout during a background scene update, with the main app waiting on a Reynard Helper thread. Do not describe this as a confirmed Gecko deadlock until symbolicated or instrumented evidence establishes it.
