# Reynard Host Lifecycle-to-Gecko Activity Bridge Audit 01

Date: 2026-12-09

## Source pins

Reynard source:
- Repository: `minh-ton/reynard-browser`
- Tag: `0.24.3`
- Gecko submodule: `33d569888c777e03a147c8318550602589eca55d`

Files inspected in Reynard:
- `browser/Reynard/SceneDelegate.swift`
- `browser/Reynard/Client/Windows/BrowserWindow.swift`
- `browser/Reynard/Client/SessionManagement/SessionManager.swift`
- `browser/GeckoView/Session/GeckoSession.swift`
- `browser/GeckoView/View/GeckoView.swift`
- `browser/Reynard/Client/Interface/ContentView/WebContentView.swift`
- `browser/Reynard/Client/TabManagement/TabManager.swift`
- `browser/Reynard/JIT/Services/BackgroundAudioManager.swift`
- `browser/Reynard/Resources/Info.plist`

Files inspected in pinned Gecko:
- `mobile/shared/modules/geckoview/GeckoViewContent.sys.mjs`
- `mobile/shared/chrome/geckoview/geckoview.js`
- `dom/media/mediaelement/HTMLMediaElement.cpp`
- `toolkit/content/widgets/browser-custom-element.mjs`

## 1. The host-to-Gecko foreground lifecycle bridge exists and is connected

The actual path is:

`SceneDelegate.sceneDidEnterBackground(false)`
→ `BrowserWindow.setForeground(false)`
→ `SessionManager.setApplicationForeground(false)`
→ active sessions in `sessionsRequestedActive` receive `GeckoSession.setActive(false)`
→ dispatcher sends `GeckoView:SetActive`
→ Gecko's `GeckoViewContent.sys.mjs` sets `browser.docShellIsActive = false`.

The foreground path mirrors this with `true`.

This corrects the earlier incomplete conclusion from inspecting only Gecko's UIKit AppShell delegate: the iOS host app itself does forward foreground/background state into GeckoView session activity. The Gecko AppShell callbacks being log-only does not mean the embedder lacks lifecycle handling.

## 2. Resign-active is deliberately different from entering background

`SceneDelegate.sceneWillResignActive()` calls `BrowserWindow.sceneWillResignActive()`, which:
- stops screen-orientation monitoring;
- calls `SessionManager.applicationWillResignActive()`;
- persists session state under a short UIKit background task.

It does not mark the session inactive at this point.

Only `sceneDidEnterBackground()` changes `isApplicationForeground` and dispatches `SetActive(false)`.

This distinction avoids treating transient interruptions (e.g. system overlays or app-switcher transitions) as an immediate full background state. Do not merge these callbacks or pause Gecko merely on resign-active without testing the consequences.

## 3. Gecko receives a docshell-active state, not a universal process pause

Gecko's `GeckoViewContent.sys.mjs` handles `GeckoView:SetActive` by setting `this.browser.docShellIsActive`.

This participates in Gecko's existing inactive-document/PresShell/RefreshDriver throttling. It does not stop the whole Gecko process, all workers, all networking, or all media pipelines.

The GeckoView initialization code also sets `browser.preserveLayers(true)` and starts the browser active. The host subsequently manages active state through SetActive.

## 4. Critical media policy: Reynard sets suspendMediaWhenInactive=false

The iOS `GeckoSession.open()` settings explicitly include:

`"suspendMediaWhenInactive": false`

In the pinned Gecko source, `HTMLMediaElement::ShouldBeSuspendedByInactiveDocShell()` returns true only when both:
- the owning BrowsingContext is inactive; and
- the top BrowsingContext's `suspendMediaWhenInactive` setting is true.

Because Reynard sets this setting false, changing a session to inactive does not, by this policy, automatically suspend HTMLMediaElement playback.

This is an important audio-compatibility choice: a background/inactive session can continue media playback. It also means that background video elements may not be automatically suspended by this particular inactive-docshell policy. It is a plausible source of avoidable decode/network work if a page keeps video running after it is no longer visible, but this is not proof that a given page continues decoding or that it causes measured heat.

Do not simply flip the setting to true globally: that could stop intended background audio and live-stream audio. Any selective audio-preserving/video-suspending policy needs media-element-level evidence and tests, including WebAudio, MSE, WebCodecs, Canvas/WebGL players, PiP, and audio-only streams.

## 5. Tab visibility and session activity are separate

`WebContentView.setVisibility()` only changes the native UIKit view's `isHidden` state and scroll-to-top behavior. It is not the Gecko activity control.

The Gecko activity control is managed by `SessionManager.activate/deactivate`:
- active session: `setActive(isApplicationForeground)`, `setFocused(true)`;
- deactivated session: `setFocused(false)`, `setActive(false)`.

Thus switching tabs and hiding a view have distinct effects. A native view being hidden alone does not establish that the corresponding Gecko docshell is inactive; session-manager activation state is the important control.

## 6. Background audio and keepalive observations

The app Info.plist declares background modes `audio`, `fetch`, and `processing`. These declarations do not grant unlimited background CPU execution; actual runtime behavior depends on the relevant permitted task/audio use and iOS scheduling.

The source tree contains `BackgroundAudioManager.swift`, which:
- configures an `AVAudioSession` playback category with `.mixWithOthers`;
- runs a silent looping AVAudioEngine player;
- starts a main-run-loop health-check timer every 2 seconds while its `start()` state is active.

A repository code search did not find a call site for `BackgroundAudioManager.shared.start/stop` in the pinned 0.24.3 source. Therefore this audit does not treat that timer or silent engine as active runtime work. Confirm the exact built target/linkage and any runtime invocation before changing or removing it.

The separate Gecko cubeb audio-mix patch and the app-level silent keepalive manager have different purposes and must not be conflated.

## 7. Main optimization opportunity: distinguish background video from required background audio

The existing architecture already:
- marks background sessions inactive;
- uses Gecko's docshell/PresShell/RefreshDriver inactive behavior;
- preserves media from automatic inactive-docshell suspension by setting the media policy false.

The remaining candidate is a more selective policy for video-only visual work in inactive sessions, while preserving:
- audio output and audio session;
- audio-only HTMLMediaElement and WebAudio;
- live-stream audio;
- media session controls;
- PiP / externally visible playback;
- any media path required by a site.

Before implementing anything, measure actual inactive-session behavior. The user's Canvas/WebGL live player may not use the normal HTMLMediaElement path for video frames, and may have an audio track handled separately. Instrumentation must be opt-in and aggregated, not per-frame logging.

## 8. Required next tests

On physical iOS 15 and 16 devices:
1. Foreground visible page with no media.
2. Backgrounded app with no media.
3. Backgrounded app with audio-only HTML media.
4. Backgrounded app with video+audio HTML media.
5. Backgrounded app with the actual Canvas/WebGL live player.
6. Foreground live player while switching between tabs.
7. PiP playback if supported.

Record:
- whether the process is actually suspended by iOS;
- whether media audio continues;
- video decoder activity and frame delivery after backgrounding;
- content-process CPU, compositor CPU, socket activity, and wakeups;
- audio interruptions and resume correctness;
- thermal and energy over matched A/B runs.

## Optimization decision

No code patch is proposed in this audit.

Do not:
- conclude the app has no lifecycle forwarding based only on Gecko's AppShell delegate;
- equate a hidden UIView with an inactive Gecko docshell;
- globally set `suspendMediaWhenInactive=true`;
- globally freeze Gecko or disable all media on background;
- assume `UIBackgroundModes` permits unlimited background execution;
- treat the 2-second keepalive timer as active without proving a call site;
- claim reduced heat or battery consumption without device A/B evidence.

## Validation status

- Reynard source tag inspected: yes.
- Host scene lifecycle → SessionManager → GeckoSession bridge traced: yes.
- Gecko SetActive → docshellIsActive handler traced: yes.
- Inactive-docshell media suspension policy traced: yes.
- Background audio keepalive class inspected: yes.
- Runtime invocation of keepalive class confirmed: no.
- Full live-player decode path identified: no.
- Patch/build/device validation: not applicable.
- Thermal/power improvement measured: no.
