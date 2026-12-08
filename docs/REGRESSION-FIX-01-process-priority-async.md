# Regression fix 01: asynchronous Gecko process-priority registration

## Target

- Upstream: `minh-ton/reynard-browser`
- Baseline: `0.24.3`
- Device under investigation: iPhone 12 mini, iOS 16.2, TrollStore
- Crash report: `2026-12-07`, background `scene-update` watchdog termination

## Evidence

The 0.24.3 patch `patches/ipc/glue/NSExtensionProcessPriority.mm.patch` registers Gecko child processes by calling `dispatch_sync(ProcessPriorityQueue(), ...)`. Inside that queue block it calls `UpdateAssertion()`, which creates and acquires a RunningBoard assertion. The same synchronous registration call is already present in 0.24.2, while this patch is absent from the 0.22.1 and 0.23.1 tags. The 0.24.2-to-0.24.3 patch delta changes the iOS 15–18 non-interactive attribute from `Workspace-ForegroundSuspendable` to `Workspace-BackgroundActive`; therefore the synchronous wait is a concrete blocking risk in the later process-priority implementation, but it is not by itself proof of a regression introduced specifically in 0.24.3.

This means the caller of `NSExtensionProcessPriority::Register()` cannot return until the serial process-priority queue has completed the assertion update. If RunningBoard assertion acquisition or earlier queue work is delayed during an app lifecycle transition, the registering thread is synchronously held up.

The supplied crash report was a background `scene-update` watchdog termination. Its stack summary showed a wait involving the main application and the Gecko Helper process. This does not prove that `Register()` caused the wait, but the synchronous registration path is a concrete, avoidable blocking point in the newer process-priority implementation and is a high-priority candidate.

## Change

The overlay replaces only:

```objc
dispatch_sync(ProcessPriorityQueue(), ^{
```

with:

```objc
dispatch_async(ProcessPriorityQueue(), ^{
```

in `NSExtensionProcessPriority::Register()`.

The serial queue is retained. Registration, process-priority updates, foreground transitions, and unregister operations continue to be ordered on the same queue. The caller no longer waits synchronously for RunningBoard assertion acquisition.

## Why JIT is preserved

This change does not modify `JITController`, `JITEnabler`, ptrace attachment, child-process JIT reporting, Gecko's JIT runtime flags, or the JIT preference. JIT remains enabled and usable. It only removes a synchronous wait from Gecko process-priority registration.

## Risk and validation

- This is a targeted non-blocking mitigation, not a confirmed root-cause resolution. The 0.24.3-specific RunningBoard attribute change is retained because it is part of the upstream iOS 15–18 GPU-priority correction; this override does not roll that correction back.
- The process-priority assertion may be applied slightly later because registration is now queued asynchronously. Subsequent priority changes and unregister operations use the same serial queue, preserving their order.
- No Xcode build or iPhone device validation has been completed yet.
- Required validation: build the overlay against upstream 0.24.3; verify app launch, new-tab creation, JIT in Gecko content processes, background/foreground transitions, media playback, PiP, and repeated app switching.
- Do not claim the watchdog issue is fixed until a device build has been exercised.
