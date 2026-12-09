# Inactive-Session Media and OffscreenCanvas Presentation Audit 01

Date: 2026-12-09

## Source pins

- Reynard: `minh-ton/reynard-browser`, tag `0.24.3`.
- Gecko: `mozilla-firefox/firefox`, `FIREFOX_161_0_1_RELEASE`, commit `33d569888c777e03a147c8318550602589eca55d`.

## 1. Correct interpretation of the inactive-media policy

Reynard's iOS GeckoSession settings set:

`"suspendMediaWhenInactive": false`

Pinned Gecko implements:

`HTMLMediaElement::ShouldBeSuspendedByInactiveDocShell()`

as:

`bc && !bc->IsActive() && bc->Top()->GetSuspendMediaWhenInactive()`

The setting therefore controls the additional policy that suspends HTML media when the BrowsingContext is inactive. It does not disable suspension for a document that is genuinely inactive in the content-viewer/BFCache sense.

The actual decision in `HTMLMediaElement::NotifyOwnerDocumentActivityChanged()` is:

`!OwnerDoc()->IsActive() || ShouldBeSuspendedByInactiveDocShell()`

The first condition is independent of `suspendMediaWhenInactive`; the second is the optional inactive-docshell policy.

The Gecko test `dom/media/test/test_suspend_media_by_inactive_docshell.html` explicitly:
1. starts a looping video;
2. sets `browsingContext.top.suspendMediaWhenInactive = true`;
3. toggles `browsingContext.top.isActive` false/true;
4. waits for `MozMediaSuspendChanged`;
5. verifies suspended state tracks the inactive/active transition.

This confirms that the flag is a real runtime switch, not merely an autoplay preference.

When suspension occurs, `HTMLMediaElement::SuspendOrResumeElement(true)`:
- pauses and suspends the decoder;
- enables delayed seek mode;
- blocks media element event delivery and queues events;
- stops the media-control key listener;
- updates source-stream/audio-channel playing state.

When resumed, it resumes the decoder and restarts playback if the element was not user-paused and the decoder has not ended.

### Decision

Do not set this flag to true globally in the current build. Reynard deliberately leaves it false, which permits HTML media playback to continue when the browsing context is inactive. This is consistent with preserving background audio, but can also permit video+audio HTML media to continue its decode/presentation pipeline while the tab is inactive.

The safe optimization question is selective video suspension with audio preservation, not global media suspension. That requires separate tests for audio-only, video+audio, WebAudio, MSE, PiP, and the user's Canvas/WebGL player. The HTMLMediaElement policy does not govern a custom Canvas/WebGL player that decodes or renders outside an HTML media element.

## 2. OffscreenCanvas has an existing inactive-presentation gate

The Gecko source has a useful mechanism for canvases transferred to OffscreenCanvas:

- `HTMLCanvasElement::TransferControlToOffscreen()` creates an `OffscreenCanvasDisplayHelper`, registers it as a document activity observer, and initializes presentation state from the top BrowsingContext's `IsActive()`.
- `Document::NotifyActivityChanged()` enumerates registered observers.
- Its callback calls `HTMLCanvasElement::NotifyOwnerDocumentActivityChanged()`.
- That method calls `OffscreenCanvasDisplayHelper::SetPresentationEnabled(bc && bc->IsActive())`.

When presentation is disabled, `OffscreenCanvasDisplayHelper::CommitFrameToCompositor()`:
- returns before constructing/submitting a new compositor image/texture;
- sets `mPendingPresent = true`;
- leaves drawn content in the context's own buffers;
- presents the latest frame when presentation is enabled again.

The helper's header explicitly documents that frames are kept in context buffers while presentation is disabled and the latest one is presented when re-enabled. This avoids piling up textures that the compositor cannot consume.

### Important limitation

This is a presentation gate, not a worker/rendering shutdown:
- it does not terminate the worker;
- it does not stop JavaScript timers or worker loops;
- it does not stop the WebGL/2D context from drawing into its own buffers;
- it prevents the OffscreenCanvas helper from handing each new frame to the compositor while inactive.

Thus it can reduce compositor-facing texture submission and queue pressure, but it does not prove CPU/GPU rendering work stops.

It also applies to the transferred OffscreenCanvas placeholder path. It is not a general throttle for ordinary main-thread `HTMLCanvasElement` WebGL rendering.

## 3. Relevance to the reported live player

The previously inspected live player exposes a regular `#CanvasPlayer canvas` with WebGL2. That observation alone does not establish:
- whether the canvas is transferred to OffscreenCanvas;
- whether frames are decoded by WebCodecs, JavaScript/WASM, a worker, or a native media element;
- whether the draw loop uses requestAnimationFrame, timers, or worker scheduling;
- whether the page keeps drawing after the app/tab becomes inactive.

If it is an ordinary main-thread WebGL canvas, the OffscreenCanvas presentation gate does not automatically cover it. Existing document frame-request throttling and background timer policies may reduce scheduling, but must be checked against the actual page's scheduling mechanism.

If it is an OffscreenCanvas placeholder, Gecko already has a mechanism to suppress compositor presentation while retaining the latest frame. The worker may nevertheless continue decoding and drawing.

## 4. Next source and runtime questions

1. Verify how GeckoView's SetActive state changes the BrowsingContext active bit and document visibility/activity notifications in this iOS embedder.
2. Confirm whether the OffscreenCanvas activity observer is notified on the iOS app-background transition in the current host integration.
3. Identify whether the target page uses a transferred OffscreenCanvas or a normal canvas.
4. Inspect WebGL command submission and worker scheduling for inactive documents; do not infer this from canvas presence alone.
5. On device, compare foreground/background worker CPU, WebGL command rate, compositor texture submissions, decoder activity, and audio continuity.

## 5. No-change decision

No patch is proposed in this audit.

Do not:
- globally enable `suspendMediaWhenInactive`;
- pause all HTML media to reduce video work;
- assume OffscreenCanvas presentation suppression stops its worker or renderer;
- apply the OffscreenCanvas mechanism to ordinary main-thread WebGL without evidence;
- add per-frame logs or continuous polling;
- claim heat or battery improvements without physical-device A/B measurements.

## Validation status

- HTMLMediaElement inactive-docshell policy traced: yes.
- Gecko regression test for inactive-docshell media suspension inspected: yes.
- Decoder suspend/resume and event-blocking behavior traced: yes.
- OffscreenCanvas activity observer and presentation gate traced: yes.
- OffscreenCanvas worker/render shutdown established: no; the code does not implement such a shutdown in this helper.
- Ordinary main-thread WebGL background throttling established: no.
- Patch/build/device validation: not applicable.
- Thermal/power improvement measured: no.
