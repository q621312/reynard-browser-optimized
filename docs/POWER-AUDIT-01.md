# Background power audit 01 — Reynard 0.24.3

Target: iPhone 12 mini, iOS 16.2, TrollStore. Baseline: upstream tag 0.24.3.

## Confirmed lifecycle work

When the scene resigns active, BrowserWindow calls SessionManager.applicationWillResignActive(), which starts a background task and asynchronously awaits flushSessionState() for each session requested active, then flushes pending tab-store writes.

When the scene enters background, BrowserWindow.setForeground(false) calls SessionManager.setApplicationForeground(false). That method calls GeckoSession.setActive(false) for each session. GeckoSession.setActive(false) dispatches GeckoView:SetActive(false) and then dispatches another GeckoView:FlushSessionState.

The upstream GeckoViewTab patch makes FlushSessionState await frameLoader.requestTabStateFlush() and invoke the callback when the request completes. Therefore, the two lifecycle paths can produce two actual Gecko state-flush operations around one background transition.

## Why this is not changed yet

The second flush occurs after GeckoView:SetActive(false), while the SessionManager persistence flush is initiated during sceneWillResignActive. The post-deactivation flush may intentionally capture state after the active-state transition. Removing either flush without confirming Gecko-side ordering could lose the last session state or weaken suspension reliability.

This is a measured optimization candidate, not a confirmed defect. Keep both paths until GeckoView's SetActive handling and the ordering guarantees are verified or a trace shows the duplicate flush is materially costly.

## Other observations

- SessionManager's 180-second Task.sleep is a one-shot, cancellable form-data priority hint timeout, not a polling loop.
- UniversalLinkManager's five-second sleep is a one-shot timeout for an in-progress external-link decision.
- Repository code search found no Timer.scheduledTimer or DispatchSourceTimer matches in the app source.
- On iOS 16.2, the TXM support guard in JITController returns false, so the background-audio keepalive branch is not used on this target. Do not add an audio keepalive or alter JIT as a battery workaround.
- Gecko session deactivation is already requested on background. Do not add global process killing, arbitrary background timers, or media throttling; those could break PiP, playback, or tab restoration.

## Next safe work

1. Inspect the Gecko-side SetActive(false) implementation and confirm whether the post-deactivation flush is required.
2. Use device traces to compare background transition CPU/IPC before and after any deduplication candidate.
3. Keep JIT, PiP, and media behavior unchanged unless a specific measured regression is isolated.
