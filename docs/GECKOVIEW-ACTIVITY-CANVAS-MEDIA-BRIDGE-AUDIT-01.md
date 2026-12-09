# GeckoView Activity → Document Visibility → Canvas/Media Audit

Pinned source: Firefox `FIREFOX_161_0_1_RELEASE`, commit `33d569888c777e03a147c8318550602589eca55d`.
Scope: trace Reynard's existing `GeckoView:SetActive` background transition into Gecko document activity, canvas presentation, and HTML media. This is source audit only; no code patch, build, or device measurement.

## 1. Confirmed activity-to-visibility chain

Pinned `mobile/shared/modules/geckoview/GeckoViewContent.sys.mjs` handles:

```js
case "GeckoView:SetActive":
  this.browser.docShellIsActive = !!aData.active;
  break;
```

Pinned `docshell/base/nsDocShell.cpp`, `nsDocShell::ActivenessMaybeChanged()`:
- Reads `mBrowsingContext->IsActive()`.
- Calls `PresShell::ActivenessMaybeChanged()` when a PresShell exists.
- Calls `mScriptGlobal->SetIsBackground(!isActive)`.
- Posts `Document::PostVisibilityUpdateEvent()` for the extant document.

Pinned `dom/base/Document.cpp`:
- `PostVisibilityUpdateEvent()` dispatches `UpdateVisibilityState()`.
- `ComputeVisibilityState()` returns Hidden when the document is not visible, has no usable outer window, or the outer window is background; otherwise Visible.
- When the state changes, `UpdateVisibilityState()` calls `NotifyActivityChanged()`.
- `NotifyActivityChanged()` enumerates registered activity observers, including HTML media elements and canvas elements; it also notifies document worker listeners through the visibility update path.

Thus the host SetActive signal reaches the document visibility/activity observer path asynchronously (posted event), provided the browsing-context active state actually changes. This is not a synchronous call directly from SetActive to each canvas/media object.

## 2. OffscreenCanvas presentation is gated

Pinned `dom/html/HTMLCanvasElement.cpp`:
- `TransferControlToOffscreen()` creates `OffscreenCanvasDisplayHelper`, registers the placeholder canvas as an activity observer, and initializes presentation according to `BrowsingContext::IsActive()`.
- `NotifyOwnerDocumentActivityChanged()` does nothing unless `mOffscreenDisplay` exists; otherwise it sets presentation enabled from the owner document's BrowsingContext active state.

Pinned `dom/canvas/OffscreenCanvasDisplayHelper.cpp`:
- When presentation is disabled, `CommitFrameToCompositor()` records `mPendingPresent = true` and returns before creating/submitting the compositor image/texture.
- The comment explicitly explains this avoids piling up textures that the compositor cannot consume; latest content is presented when enabled again.
- This does not stop worker execution, JavaScript timers, WebGL drawing commands, or media decoding. It gates the OffscreenCanvas placeholder's presentation/commit path.

## 3. Ordinary main-thread canvas/WebGL is not covered by that gate

The same `HTMLCanvasElement::NotifyOwnerDocumentActivityChanged()` immediately returns when `mOffscreenDisplay` is null. A normal HTMLCanvasElement using a main-thread 2D/WebGL/WebGL2 context has no OffscreenCanvasDisplayHelper, so this particular observer callback does not pause its drawing or compositor invalidation.

The ordinary WebGL context's work is generally driven by script/API calls (for example animation-frame callbacks, timers, workers, or page-specific loops); it is not safe to infer that the WebGL context itself is automatically stopped merely because the docshell becomes inactive. PresShell/RefreshDriver activity throttling is a separate mechanism and must be considered alongside script timers and worker activity.

Implication for the user's observed `#CanvasPlayer canvas` WebGL2 element: unless runtime inspection proves it was transferred to OffscreenCanvas, the existing OffscreenCanvas presentation gate is not a sufficient fix for that live stream. Do not claim that it already stops the user's canvas rendering.

## 4. HTMLMediaElement behavior and background audio

Pinned `dom/media/mediaelement/HTMLMediaElement.cpp`:
- HTMLMediaElement registers as a document activity observer.
- `NotifyOwnerDocumentActivityChanged()` computes suspension as:
  `!OwnerDoc()->IsActive() || ShouldBeSuspendedByInactiveDocShell()`.
- `ShouldBeSuspendedByInactiveDocShell()` is true only when the BrowsingContext is inactive **and** its top-level `GetSuspendMediaWhenInactive()` flag is true.
- If suspension is required, `SuspendOrResumeElement()` changes decoder/media behavior; it is not a harmless visual-only pause.

Reynard 0.24.3 opens GeckoSession with `suspendMediaWhenInactive: false` (covered by the separate host audit). That disables the additional inactive-docshell suspension condition, but does not override a genuinely inactive/BFCache document (`!OwnerDoc()->IsActive()`). It therefore can allow ordinary background HTML media, including audio/video media elements, to continue when only the docshell is inactive. It is not an audio-only policy.

Pinned `dom/media/mediaelement/HTMLVideoElement.cpp`:
- `requestVideoFrameCallback()` schedules callbacks and calls `NotifyDecoderActivityChanges()` when the pending-callback state changes.
- This establishes that rVFC participation is part of decoder activity accounting, but this audit has not established that callbacks keep firing at a particular rate after the document becomes hidden. That needs a focused runtime/test trace; do not infer a fixed background callback cadence.

## 5. What this means for optimization

Confirmed existing protection:
- Inactive document visibility can stop OffscreenCanvas placeholder frame submissions, avoiding compositor texture accumulation.

Not covered by that protection:
- Ordinary main-thread canvas WebGL/WebGL2 drawing and its JS/RAF/timer/worker producers.
- The decoder and frame production of media that remains allowed to play in the background.
- App-level background execution/suspension imposed by iOS itself.

Do not globally enable `suspendMediaWhenInactive`: it can break the requested background music/audio coexistence and may suspend video+audio indiscriminately. Do not globally destroy, lose, or disable WebGL contexts on background transitions.

## 6. Required next evidence before implementation

1. On the actual live page, identify whether the visible canvas was transferred to OffscreenCanvas (inspect page code/runtime; ordinary DOM inspection alone may not reveal worker ownership reliably).
2. Determine whether video is HTMLMediaElement/MSE, WebCodecs, JS/WASM decode, or a custom stream pipeline feeding WebGL.
3. On background/foreground transitions, collect bounded aggregate counts/timing for RAF callbacks, timer callbacks, worker activity, rVFC callbacks, decoder output frames, and canvas commits; no per-frame logging or permanent polling.
4. Test audio-only, video+audio, WebAudio, MSE, WebCodecs/custom canvas, and PiP separately. Preserve audio while selectively suppressing only visual work that is demonstrably unnecessary.
5. Verify the iOS host lifecycle and actual process suspension behavior on devices; source code alone cannot establish the runtime scheduling or thermal result.

## Status

- Activity-to-visibility chain: Audited.
- OffscreenCanvas presentation gate: Audited.
- Ordinary main-thread WebGL background behavior: Scope boundary identified; exact live-page producer still unknown.
- Background HTML media policy: Audited.
- Proposed code changes: None.
- Applied patches: None in this audit.
- Build: Not started.
- Device verification / measured thermal improvement: Not performed.
