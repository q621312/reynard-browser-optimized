# iOS Lifecycle, Background Throttling, and Audio-Safe Rendering Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `widget/uikit/nsAppShell.mm`
  - `widget/uikit/nsWindow.mm`
  - `dom/base/Document.cpp`
  - `layout/base/PresShell.cpp`
  - `layout/base/nsRefreshDriver.cpp`
  - `dom/base/TimeoutManager.cpp`
  - `gfx/layers/ipc/CompositorBridgeParent.cpp`
  - `gfx/layers/wr/WebRenderBridgeParent.cpp`

## 1. UIKit app lifecycle callbacks are currently logging-only in nsAppShell

The `AppShellDelegate` implementation in `widget/uikit/nsAppShell.mm` implements:
- `applicationDidBecomeActive:`
- `applicationWillResignActive:`
- `applicationDidReceiveMemoryWarning:`
- `applicationWillTerminate:`

The active/resign-active callbacks only emit ALOG messages. They do not directly notify Gecko's refresh driver, pause/resume the compositor, or freeze/thaw content windows.

The memory-warning callback does forward `MemoryPressureState::LowMemory` through `NS_NotifyOfMemoryPressure()`.

The same file explicitly says Gecko follows the iOS app model and does not quit when the last window closes. This is process lifetime policy; it does not establish that iOS continues scheduling arbitrary Gecko work while the app is backgrounded.

Scope caveat: this proves what this pinned Gecko UIKit AppShell delegate does, not that no embedder or application layer elsewhere can forward lifecycle state through another mechanism. That complete host integration still needs tracing in the Reynard embedding/application source.

## 2. Hidden documents and inactive PresShells already have separate throttling

`Document::ShouldThrottleFrameRequests()` returns true for hidden documents (except the testing override), inactive PresShells, painting-suppressed documents, and documents under hidden embedder elements.

`PresShell::ComputeActiveness()` derives activeness from BrowsingContext activity and BrowserChild visibility. A BrowserChild that is not visible makes the PresShell inactive. `PresShell::SetIsActive()` forwards that state to its refresh driver and propagates it to resource/subdocuments.

This is meaningful built-in protection for hidden tabs and invisible frames. It does not imply every script timer, worker, network request, or media decoder is stopped.

## 3. RefreshDriver and requestAnimationFrame are not the same as the app lifecycle

The refresh-driver timer registers with the VsyncDispatcher when it starts and removes its observer when stopped. Refresh ticks execute the attached drivers; per-document frame-request collection additionally skips documents whose `ShouldThrottleFrameRequests()` returns true.

Thus inactive/hidden page rAF work is already throttled in the document pipeline. Do not add a second periodic timer to police hidden tabs. Also do not globally stop the refresh driver when any one document becomes hidden: other visible documents, browser UI, PiP, or active media-related work may still need service.

## 4. JavaScript timers have an audio-active exception

`TimeoutManager::IsActive()` considers a window/worker active if it is a chrome context/worker or if `mGlobalObject.IsPlayingAudio()` is true. Background timer state and execution budget depend on this active/background classification.

`RunTimeout()` returns immediately for suspended globals and uses bounded callback execution budgets. Therefore:
- suspended windows do not run normal timeout callbacks;
- audio-playing globals are intentionally treated as active for timer policy;
- a page that is actively playing audio may retain more timer activity than an ordinary background page.

This is a deliberate compatibility behavior. A blanket “pause all JS in background” patch would risk breaking web audio, media controls, streaming state, and sites that coordinate audio playback with timers.

## 5. Compositor pause/resume exists, but the audited UIKit app callbacks do not invoke it

`CompositorBridgeParent::PauseComposition()` sets `mPaused` and calls `WebRenderBridgeParent::Pause()`. `ScheduleComposition()` returns without scheduling new frames while paused.

`ResumeComposition()` resumes the widget and WebRender bridge, clears `mPaused`, and forces one composition to refresh the surface.

These are suitable lifecycle primitives, but the audited `nsAppShell.mm` active/resign callbacks do not call them. The path that decides when to send compositor pause/resume messages must be identified in the Reynard host/embedder layer before changing Gecko core behavior.

## 6. Audio-safe optimization boundary

For the user's desired scenario (web live video/audio while another app's music may continue, or web audio continuing in background), distinguish:
- audio rendering/output and audio session;
- media decoder/audio sink work required for playback;
- video decoding and frame presentation;
- page JavaScript timers/workers;
- refresh-driver and compositor frame generation;
- browser chrome/UI updates.

A background app can be suspended by iOS unless it has an allowed background execution mode; source inspection alone cannot establish the app's entitlement, actual audio-session category, or runtime suspension behavior.

The safest optimization candidate is not to freeze the whole Gecko process. It is to ensure the embedder communicates visibility/lifecycle accurately, then suppress only work that is provably visual-only and no longer needed, while preserving active audio and required media pipeline work. This must be verified on physical iOS 15/16 devices with the actual app entitlements and audio-session configuration.

## 7. Next required tracing

Before any patch:
1. Trace Reynard's iOS host/application lifecycle notifications and whether they reach Gecko's BrowserChild visibility / BrowsingContext activity state.
2. Trace the exact code that sends compositor `Pause` / `Resume` messages on UIKit.
3. Confirm whether app backgrounding suspends the process during audio playback on the target app configuration.
4. Confirm the relationship between `IsPlayingAudio()`, active media elements, and the user's WebGL/Canvas live player.
5. Measure background CPU/wakeups with: silent hidden page, active web audio, active video+audio, and foreground live stream.

## Optimization decision

No code patch is proposed in this audit.

Do not:
- equate `applicationWillResignActive` with confirmed background suspension;
- globally suspend Gecko threads;
- pause all media decoders when the app becomes inactive;
- treat a page playing audio as an ordinary background page;
- disable compositor/refresh-driver services without identifying all their consumers;
- infer that hidden-tab rAF throttling stops timers, workers, network, or native media;
- claim power or thermal improvement without matched device A/B measurements.

## Validation status

- Exact pinned source inspected: yes.
- UIKit delegate lifecycle callbacks reviewed: yes.
- Hidden/inactive document rAF throttling traced: yes.
- Audio-active timer policy traced: yes.
- Compositor pause/resume primitives traced: yes.
- Complete Reynard host lifecycle forwarding traced: no.
- iOS background entitlement/runtime suspension verified: no.
- Patch/build/device validation: not applicable.
- Thermal/power improvement measured: no.
