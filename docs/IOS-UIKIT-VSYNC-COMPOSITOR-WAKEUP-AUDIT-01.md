# Gecko UIKit Vsync and Compositor Wakeup Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `gfx/thebes/gfxPlatform.cpp`
  - `gfx/thebes/gfxPlatformMac.cpp`
  - `gfx/thebes/SoftwareVsyncSource.cpp`
  - `widget/VsyncDispatcher.cpp`
  - `widget/InProcessCompositorWidget.cpp`
  - `gfx/layers/ipc/CompositorVsyncScheduler.cpp`
  - `gfx/layers/wr/WebRenderBridgeParent.cpp`
  - `widget/uikit/nsWindow.mm`
  - `widget/uikit/nsAppShell.mm`

## 1. Important UIKit finding: hardware vsync currently falls back to software vsync

The pinned `gfxPlatformMac::CreateGlobalHardwareVsyncSource()` has two branches:
- `MOZ_WIDGET_COCOA`: create and enable `OSXVsyncSource` backed by `CVDisplayLink`;
- non-Cocoa Apple build: explicit `TODO: CADisplayLink`, returning `GetSoftwareVsyncSource()`.

The UIKit/iOS build is the non-Cocoa Apple path. Thus this pinned iOS implementation does not use a native `CADisplayLink` hardware callback for Gecko's global vsync source; it falls back to Gecko's software vsync source.

This is a source-level architecture finding, not a measured cause of the user's live-video heat.

## 2. SoftwareVsyncSource is a periodic thread timer, not display-driven timing

The software source creates a dedicated `SoftwareVsyncThread`. When enabled, it sends a vsync immediately and schedules the next notification using a delayed task based on the configured interval. The default software rate is 60 Hz when `layout.frame_rate` is auto/non-positive; a positive pref explicitly selects a software rate.

The thread exists for the lifetime of the source, but its repeating delayed-task chain is cancelled by `DisableVsync()`. This distinction matters: a persistent thread does not mean it continuously wakes at 60 Hz.

## 3. VsyncDispatcher already gates source activity by observer demand

`VsyncDispatcher::UpdateVsyncStatus()` enables the underlying source when the first compositor or main-thread observer is registered, and disables it when the last observer is removed. It therefore avoids a permanent vsync loop when no observer needs notifications.

`CompositorVsyncScheduler` also observes only after a composition is requested. It coalesces pending composite tasks, and after enough vsync notifications arrive without a pending composition it calls `UnobserveVsync()`. The threshold is preference-controlled.

Do not add a second independent timer or duplicate visibility polling before understanding these existing gates.

## 4. UIKit window visibility and compositor-vsync observation are separate controls

`nsWindow::Show(false)` hides the native view; `Show(true)` reveals it and requests a display update. `Invalidate()` returns early when the widget is not visible.

However, this widget visibility flag is not itself the same object/state as the VsyncDispatcher observer set. The audited path does not prove that hiding a UIKit view immediately removes every compositor or refresh-driver observer. That requires tracing the embedder's window lifecycle and the compositor bridge's observer ownership end-to-end.

Similarly, `nsAppShell` explicitly documents that Gecko on iOS follows the app model and does not exit merely because the last window closes. That is a lifetime policy, not proof that the OS keeps executing Gecko continuously while the app is background-suspended.

## 5. CADisplayLink is a plausible platform integration, but not a drop-in replacement

Apple documents CADisplayLink as a run-loop callback synchronized to display updates. It exposes timestamps/target timestamps, can be paused or invalidated, and the actual frame rate may be adjusted by system policy, Low Power Mode, thermal state and accessibility settings.

But a CADisplayLink callback normally runs through the app's run loop, while Gecko's compositor vsync observer path expects notification from a non-main dispatch thread (the compositor scheduler asserts this in debug builds for the normal path). A correct UIKit implementation therefore needs deliberate thread handoff, timestamp conversion, lifetime management, run-loop mode selection, and background/foreground handling. It must not call the existing compositor observer directly from the main-thread callback.

The integration must also preserve the existing VsyncDispatcher first-observer/last-observer enable/disable behavior. CADisplayLink should be paused/invalidated when no observer needs it and correctly resumed after foregrounding.

## 6. High-value optimization candidate

The strongest platform-level candidate found in this pass is to implement a proper UIKit `CADisplayLink`-backed VsyncSource, replacing the software 60 Hz timer fallback where safe.

Potential benefits to investigate:
- better alignment with actual display presentation times;
- less timer/display phase drift;
- system-managed frame cadence under Low Power Mode and thermal pressure;
- possibly fewer unnecessary wakeups compared with a fixed software timer.

These are hypotheses, not established benefits. CADisplayLink itself can still generate frequent callbacks while active, so it must remain demand-driven. The callback/thread bridge could also add overhead if implemented poorly.

## 7. What must be measured before implementation is accepted

On iOS 15 and 16, compare current software source with a prototype native source using the same page and workload:
- callback count and callback thread CPU time;
- compositor composite count and skipped-vsync count;
- display presentation cadence and dropped frames;
- main-thread and compositor-thread wakeups;
- live stream smoothness and input latency;
- foreground/background transition correctness;
- Low Power Mode and thermal-state behavior;
- energy/thermal measurements over matched runs.

Test static page, animated page, Canvas/WebGL live stream, and hidden-tab scenarios separately.

## Optimization decision

No code patch is proposed in this audit.

Do not:
- simply change `layout.frame_rate` to 30;
- add a second CADisplayLink while leaving software vsync active;
- invoke compositor observers directly from the CADisplayLink main-thread callback;
- disable VsyncDispatcher demand gating;
- assume hiding the UIView automatically stops all refresh/compositor activity;
- assume iOS app background suspension behavior from Gecko's last-window lifetime comment;
- claim lower heat or battery consumption without device A/B measurements.

## Validation status

- Exact pinned source inspected: yes.
- UIKit software-vsync fallback identified: yes.
- Existing observer-demand gating traced: yes.
- Full UIKit foreground/background observer lifecycle traced: no.
- CADisplayLink implementation: no.
- Performance bottleneck demonstrated: no.
- Patch/build/device validation: not applicable.
- Thermal/power improvement measured: no.
