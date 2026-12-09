# Worker Freeze Call-Path and WebGL Upload Diagnostic Audit 01

Date: 2026-12-09  
Repository under development: `q621312/reynard-browser-optimized`  
Target Gecko source: `mozilla-firefox/firefox`  
Pinned Gecko ref: `33d569888c777e03a147c8318550602589eca55d` (`FIREFOX_161_0_1_RELEASE`)

## Scope

Continue the live-video workload investigation by answering two questions:

1. Does GeckoView's ordinary docshell activity transition freeze dedicated workers?
2. Can the existing WebGL GPU-copy fallback warning be used as a bounded diagnostic, without introducing per-frame logging or a new hot-path counter?

This is source audit only. No Gecko or Reynard source patch is proposed or applied. No build or device test was run.

## 1. Worker freeze is not equivalent to docshell inactivity

### Actual freeze/thaw path

In `dom/base/nsGlobalWindowInner.cpp`:

- `nsGlobalWindowInner::Freeze()` first calls `Suspend()`, then `FreezeInternal()`.
- On the first effective freeze depth, `FreezeInternal()` calls `FreezeWorkersForWindow(*this)`.
- It also freezes pinned SharedWorkers, the window TimeoutManager, and its ClientSource, then notifies global freeze observers.
- `ThawInternal()` reverses the sequence and calls `ThawWorkersForWindow(*this)`.

In `dom/workers/RuntimeService.cpp`:

- `RuntimeService::FreezeWorkersForWindow()` iterates `GetWorkersForWindow(aWindow)` and calls `worker->Freeze(&aWindow)`.
- `ThawWorkersForWindow()` calls `worker->Thaw(&aWindow)`.
- Separate APIs exist for `UpdateWorkersBackgroundState()`, `SuspendWorkersForWindow()`, and `ResumeWorkersForWindow()`. These are not aliases for Freeze/Thaw.

In `dom/workers/WorkerPrivate.cpp`:

- `Freeze()` sets `mParentFrozen`, pauses the top-level worker debuggee event queue where applicable, disables debugger paths, and dispatches `FreezeRunnable`.
- `FreezeInternal()` marks the worker frozen, freezes its ClientSource, recursively freezes child workers, and calls the worker TimeoutManager's `Suspend()` and `Freeze()`.
- `ThawInternal()` reverses those operations: thaws TimeoutManager, resumes it, thaws children, and thaws ClientSource.
- Child workers inherit a frozen parent state during construction; a newly created dedicated worker also checks whether its owning inner window is already frozen.

### What this does not prove

Reynard's previously audited bridge:

`GeckoView:SetActive(false)` → `browser.docShellIsActive = false`

updates document / PresShell activity. The audited path does not call `nsGlobalWindowInner::Freeze()`, `FreezeWorkersForWindow()`, or `WorkerPrivate::Freeze()`.

Therefore:

- A GeckoView inactive transition is not evidence that dedicated Workers have been frozen.
- Inactive document / PresShell refresh throttling and Worker TimeoutManager background throttling are distinct from full Worker Freeze.
- The existence of Freeze/Thaw does not justify calling it whenever Reynard backgrounds a tab.
- BFCache/page lifecycle freezing may invoke the separate window Freeze path; it must not be generalized to every hidden tab or background app transition.

### Engineering decision

Do not add a host-level blanket Worker Freeze patch. It could halt a WebCodecs decode worker, a custom JS/WASM decode loop, audio processing, or a worker needed for playback continuity. Before considering selective pause policy, the actual page workload must identify worker roles and prove that a worker is visual-only and safely resumable. Preserve audio, WebRTC, MSE, WebCodecs, PiP, and foreground restoration semantics.

## 2. Existing WebGL GPU-copy fallback warning is a bounded diagnostic

### Source path

In `dom/canvas/ClientWebGLContext.cpp`, the GPU-copy upload path computes a `fallbackReason`. When present, it calls:

`EnqueuePerfWarning("Missed GPU-copy fast-path: %s", fallbackReason->c_str())`

and then falls back to obtaining a data surface / CPU upload where possible.

In `ClientWebGLContext.h`, `EnqueuePerfWarning()` routes the message through `EnqueueError(webgl::kErrorPerfWarning, ...)`, then `EnqueueErrorImpl()` dispatches `GenerateError` to the WebGL host.

In `dom/canvas/WebGLContext.cpp`, `GenerateErrorImpl()` recognizes `kErrorPerfWarning`, checks `ShouldGeneratePerfWarnings()`, forwards a warning through `JsWarning()`, increments `mNumPerfWarnings`, and stops after the configured maximum.

In `dom/canvas/WebGLContext.h`, the cap is `StaticPrefs::webgl_perf_max_warnings()`.

Pinned `modules/libpref/init/StaticPrefList.yaml` defines:

- `webgl.perf.max-warnings`: default **0**.
- `webgl.perf.max-acceptable-fb-status-invals`: default **0**.
- `webgl.perf.spew-frame-allocs`: default **true**.

The first pref is the relevant cap for the GPU-copy fallback warning. With its default value of zero, performance warnings are suppressed. A controlled diagnostic run can temporarily set a small positive cap for the test profile, then inspect the Web Console output. This is bounded per WebGL context and uses an existing warning path; it does not require a new per-frame logger or an extra counter in the upload hot path.

### Limitations

- The warning is emitted per qualifying fallback until the per-context cap is reached; it is not an aggregate count or histogram.
- It identifies a missed fast path and reason string, but does not measure the time spent in CPU conversion, shmem copy, or GPU upload.
- The warning count is per WebGL context, not per stream or per page.
- No warning does not prove the fast path was always used: the pref may be zero, the relevant code path may not have run, or another upload path may be in use.
- Enabling warnings has a diagnostic cost. Keep the cap low and use a short, reproducible capture; do not enable verbose frame-allocation spew as a substitute for targeted measurement.

### Engineering decision

Prefer a temporary, low-cap WebGL performance-warning experiment over adding new instrumentation immediately. Capture the exact fallback reason strings during a short live-stream session, with the page and stream configuration held constant. If the same fallback reason repeats, inspect the exact descriptor type / format / state eligibility that produced it before proposing an optimization.

Do not globally disable GPU blits, force CPU upload, alter pixel formats, or modify upload selection based on a warning alone.

## 3. Next audit and validation steps

1. Trace the full producer-to-consumer path for the user's live page and establish whether it uses HTMLMediaElement/MSE, WebCodecs, JS/WASM decode, Worker, ordinary WebGL canvas, or OffscreenCanvas.
2. For WebGL fallback diagnostics, test a low positive `webgl.perf.max-warnings` cap in a controlled profile and collect only the first few reason strings per context.
3. Correlate those reasons with frame rate, dropped frames, CPU load, and thermal behavior. A warning count alone is not a performance measurement.
4. Continue network/socket wakeup audit separately; do not infer that Worker freezing or WebGL fallback is the dominant heat source.
5. Keep all source changes deferred until the audit yields a narrow, testable patch with a rollback plan.

## Status

- Worker Freeze/Thaw call path: **Audited**
- GeckoView docshell-inactive → Worker Freeze equivalence: **Not established; source paths are distinct**
- Existing WebGL GPU-copy fallback warning path: **Audited**
- Bounded diagnostic route: **Proposed; not runtime-tested**
- Source patches: **None in this audit**
- Full build: **Not started**
- Device A/B and measured thermal improvement: **Not performed**

## Pinned source files

- `dom/base/nsGlobalWindowInner.cpp`
- `dom/workers/RuntimeService.cpp`
- `dom/workers/WorkerPrivate.cpp`
- `dom/canvas/ClientWebGLContext.cpp`
- `dom/canvas/ClientWebGLContext.h`
- `dom/canvas/WebGLContext.cpp`
- `dom/canvas/WebGLContext.h`
- `modules/libpref/init/StaticPrefList.yaml`


## 4. Exact GPU-copy fast-path rejection conditions

A follow-up read of pinned `dom/canvas/TexUnpackBlob.cpp` and the full `ClientWebGLContext::TexImage()` fallback block narrows the interpretation of the diagnostic.

### Eligibility constraints in `BlitPreventReason()`

The function can reject the GPU blit path for these concrete reasons:

- source depth is not 1, or destination `zOffset` is not 0;
- non-zero `UNPACK_SKIP_PIXELS`, `UNPACK_SKIP_ROWS`, or `UNPACK_SKIP_IMAGES`;
- source alpha type and `UNPACK_PREMULTIPLY_ALPHA_WEBGL` disagree when conversion is not allowed;
- source and destination color spaces differ;
- unpack type is not `UNSIGNED_BYTE`;
- unpack format is neither `RGBA` nor an eligible `RGB` case;
- RGB/RGB8 or sRGB/SRGB8 destination renderability capability is unavailable for the required blit;
- sRGB internal formats are disallowed for the current call;
- the texture target is not 2D when the caller does not permit 3D targets.

The higher-level ClientWebGLContext path can also reject a descriptor before blitting when its descriptor type is not marked uploadable, a SurfaceDescriptorBuffer is not backed by Shmem, a GPUVideo descriptor is not a RemoteDecoder descriptor, a remote decoder video type is `TypeNone`, or `webgl.disable-DOM-blit-uploads` is enabled.

### Critical diagnostic scope limitation

The `Missed GPU-copy fast-path: ...` warning in `ClientWebGLContext::TexImage()` is inside the `if (desc->sd)` branch. It therefore diagnoses descriptor-backed upload attempts that reach this branch. It does **not** cover every possible CPU upload:

- an upload arriving without a `SurfaceDescriptor` may already be on the source-surface / inline-upload path;
- a WebGL upload path may use other conversion or copy paths without producing this particular warning;
- no warning does not establish that the user's stream avoids CPU copies.

When a fallback warning is observed, its reason should be interpreted as an eligibility failure for this specific GPU descriptor blit route, not as proof that the whole video decode/render pipeline is software-based.

### Recommended test interpretation

For a controlled run, record:
1. whether the warning appears at all;
2. the exact reason string(s);
3. whether the reason repeats during the same stream;
4. whether the page is uploading `VideoFrame`, `HTMLVideoElement`, `ImageBitmap`, or another source, if the page can be identified without modifying it.

Do not change source alpha behavior, color space, unpack parameters, texture format, or target merely to make the warning disappear. Such changes can alter page-visible color correctness or WebGL semantics. First establish the exact producer type and page-side upload parameters.


## 5. Worker background throttling is a third, separate state

A further call-site trace found `nsGlobalWindowInner::UpdateBackgroundState()` invokes `UpdateWorkersBackgroundState(*this, IsBackgroundInternal())`. This is separate from `Freeze()` / `Thaw()` and from `SuspendWorkersForWindow()` / `ResumeWorkersForWindow()`.

The worker path is:

`nsGlobalWindowInner::UpdateBackgroundState()`
→ `RuntimeService::UpdateWorkersBackgroundState()`
→ `WorkerPrivate::SetIsRunningInBackground()`
→ `ChangeBackgroundStateRunnable`
→ `WorkerPrivate::ChangeBackgroundStateInternal(true)`.

The worker-side implementation sets `mIsInBackground`. If `dom.workers.throttling.enabled` is enabled, it updates that worker's TimeoutManager background state. It also propagates the background flag to child workers. This does **not** call `FreezeInternal()`, does not set `mFrozen`, and does not itself terminate the worker event loop.

The pinned `StaticPrefList.yaml` defines `dom.workers.throttling.enabled` as `@IS_NIGHTLY_BUILD@`, meaning the compiled default is build-channel dependent (enabled for Nightly, not a universal release default). Therefore the exact Gecko build's effective pref must be checked before attributing any timer throttling to this mechanism.

### Revised worker state model

| Mechanism | What it does | Is it a blanket worker freeze? |
|---|---|---|
| Window `Freeze()/Thaw()` | Freezes/thaws worker ClientSource, child workers, and worker TimeoutManager | Yes, for the window's dedicated workers |
| Window `Suspend()/Resume()` | Parent-window pause/suspend propagation | No; separate pause state |
| `UpdateBackgroundState()` | Marks worker background; optionally updates worker TimeoutManager throttling | No |
| GeckoView `docShellIsActive=false` | Updates docshell/document activity and associated refresh/media/canvas policies | No direct Worker Freeze call found in the audited bridge |

This confirms that the browser may have a background-worker throttling mechanism without having fully frozen the worker. It still does not prove that GeckoView's activity transition reaches `UpdateBackgroundState()` in Reynard's particular embedding lifecycle; that needs a direct embedder-to-window background-state trace or runtime observation.


## 6. Correction and completed GeckoView → Worker background-state bridge

A deeper trace through the pinned GeckoView and docshell sources resolves the previously open question: the bridge **does** propagate to the window's background state through an indirect BrowsingContext/DocShell path. The earlier statement that the connection was not established is superseded by this section.

### Exact chain

1. Reynard host sends `GeckoView:SetActive` with `active: false` for an inactive GeckoSession (the host-side lifecycle bridge is documented in `REYNARD-HOST-LIFECYCLE-GECKO-ACTIVITY-MEDIA-POLICY-AUDIT-01.md`).
2. `mobile/shared/modules/geckoview/GeckoViewContent.sys.mjs` handles the message with:
   `this.browser.docShellIsActive = !!aData.active`.
3. `toolkit/content/widgets/browser-custom-element.mjs` implements the setter by assigning `this.browsingContext.isActive = val`. For a remote browser it also synchronizes `remoteTab.renderLayers`.
4. `CanonicalBrowsingContext::SetIsActive()` / `SetIsActiveInternal()` updates explicit activeness. `BrowsingContext::DidSet(FieldIndex<IDX_ExplicitActive>)` detects an effective active-state transition and calls `ActivenessChanged(isActive)`.
5. `BrowsingContext::ActivenessChanged()` walks the relevant BrowsingContext tree. For each live docshell it calls `nsDocShell::ActivenessMaybeChanged()` (and updates BrowserChild visibility where applicable).
6. `nsDocShell::ActivenessMaybeChanged()` calls `mScriptGlobal->SetIsBackground(!isActive)`.
7. `nsGlobalWindowOuter::SetIsBackground()` detects a state change and calls `nsGlobalWindowInner::UpdateBackgroundState()`.
8. `nsGlobalWindowInner::UpdateBackgroundState()` calls `UpdateWorkersBackgroundState(*this, IsBackgroundInternal())`.
9. `RuntimeService::UpdateWorkersBackgroundState()` marks each relevant worker via `WorkerPrivate::SetIsRunningInBackground()` or `SetIsRunningInForeground()`.
10. `WorkerPrivate::ChangeBackgroundStateInternal()` sets `mIsInBackground`, updates the worker TimeoutManager background budget only when `dom.workers.throttling.enabled` is enabled, and propagates the state to child workers.

This is a real indirect bridge, not merely a conceptual association. It is separate from Worker Freeze/Thaw: the background-state change does not call `FreezeInternal()`, set the worker frozen flag, or stop the Worker event loop.

### Scope and caveats

- `BrowsingContext::ActivenessChanged()` walks the relevant context tree and calls `ActivenessMaybeChanged()` for docshells. This is how subdocuments receive the window background-state update; it is not limited to the top-level document's own Window.
- The active-state update only triggers the background update when the effective background value changes. Repeated SetActive messages that do not change effective activeness do not imply repeated Worker state transitions.
- The worker timer-budget behavior is conditional on `dom.workers.throttling.enabled`.
- Pinned `StaticPrefList.yaml` sets that pref to `@IS_NIGHTLY_BUILD@`. Thus a Nightly build has it enabled by default, while a normal Release build's compiled default is false unless the embedding profile overrides it. The exact Reynard Gecko build channel and runtime pref must be inspected before claiming Worker timer throttling is active in the user's installed build.
- Even when enabled, this is TimeoutManager budget throttling, not blanket Worker suspension. Worker message events, WebCodecs decoding, WASM work, GPU commands, and native callbacks are not automatically stopped just because the worker is marked background.
- This chain proves the source-level activity-to-background-state bridge. It does not establish that a particular streaming site's worker is timer-driven, that its workload is reduced materially, or that device heat is improved.

### Revised conclusion and implementation decision

Do not add a duplicate host-side Worker background flag: Gecko already has an indirect propagation path from GeckoView session activity to window background state and then Worker background state.

Do not force Worker Freeze, change the global worker throttling pref, or modify timeout budgets yet. First verify the exact build-channel/runtime pref in the target app and classify the live page's worker workload. If the target is a Release build with worker throttling disabled, that is a distinct, evidence-based optimization candidate—but enabling it globally could break real-time decode, audio, WebRTC, and other timer-sensitive workloads. Any future experiment should be opt-in, reversible, and tested against audio continuity, video cadence, WebRTC, WebCodecs, and foreground restoration.

### Source locations for the corrected path

- `mobile/shared/modules/geckoview/GeckoViewContent.sys.mjs`
- `toolkit/content/widgets/browser-custom-element.mjs`
- `docshell/base/CanonicalBrowsingContext.h`
- `docshell/base/CanonicalBrowsingContext.cpp`
- `docshell/base/BrowsingContext.cpp`
- `docshell/base/nsDocShell.cpp`
- `dom/base/nsGlobalWindowOuter.cpp`
- `dom/base/nsGlobalWindowInner.cpp`
- `dom/workers/RuntimeService.cpp`
- `dom/workers/WorkerPrivate.cpp`
- `modules/libpref/init/StaticPrefList.yaml`


## 7. What Worker timer throttling actually protects—and its exclusions

Pinned `dom/base/TimeoutManager.cpp` clarifies that the background Worker flag is only one input to a timer-budget system. It is not a general CPU scheduler.

### Effective eligibility

`TimeoutManager::BudgetThrottlingEnabled(aIsBackground)` returns false for a Worker when `dom.workers.throttling.enabled` is false. When enabled, budget throttling still requires:

- the timeout manager has entered its throttling mode (`mBudgetThrottleTimeouts`);
- the global is not considered active (including audio playback);
- no active IndexedDB database is present;
- no active PeerConnection is present;
- no open WebSocket is present;
- the relevant background/foreground max-budget pref is not negative.

The source comments explicitly describe these exclusions. They are intended to avoid disrupting active or latency-sensitive activity. The implementation also treats chrome workers as active.

### Pinned default values relevant to background windows

The fixed `StaticPrefList.yaml` values include:

- `dom.timeout.enable_budget_timer_throttling = true`;
- `dom.timeout.background_throttling_max_budget = 50` ms;
- `dom.timeout.background_budget_regeneration_rate = 100` (one millisecond of budget regenerated per 100 ms elapsed);
- `dom.timeout.budget_throttling_max_delay = 15000` ms;
- `dom.min_background_timeout_value_without_budget_throttling = 1000` ms.

The above are the generic timeout-budget defaults. They do not override the separate Worker gate `dom.workers.throttling.enabled = @IS_NIGHTLY_BUILD@`. A Release build therefore does not gain Worker budget throttling merely because generic timer-budget throttling is enabled.

### Implication for live video

- A Worker whose work is scheduled mainly by `setTimeout` / `setInterval` may be affected when the Worker gate and all budget conditions are satisfied.
- A Worker with an open WebSocket is explicitly excluded from budget throttling by this code. This is relevant to some real-time streaming architectures, but does not establish that the user's player uses WebSockets.
- A Worker using WebRTC PeerConnections is also excluded.
- Audio playback marks the global active and prevents timer-budget throttling; this is an intentional compatibility guard.
- The budget system delays timer callbacks; it does not directly stop a continuously executing JS loop, suspend WebCodecs decoding, cancel GPU work, or stop native media decode.
- The `dom.min_background_timeout_value_without_budget_throttling` value is a separate fallback minimum delay for background timeouts when budget throttling is not active; it is not proof that every Worker timer in a Release build is delayed by exactly 1000 ms, because Worker gating, manager state, scheduling path, and other timeout policies still matter.

### Revised optimization decision

There is no safe basis to flip `dom.workers.throttling.enabled` globally for the live-video use case. If the stream uses WebSockets or WebRTC, the budget mechanism may intentionally opt out. If it uses WebCodecs with a continuously running worker loop, timer-budget throttling may not affect the decode loop at all. The right next step remains to identify the page's scheduling mechanism and inspect the actual app's effective Gecko channel/prefs before testing any change.
