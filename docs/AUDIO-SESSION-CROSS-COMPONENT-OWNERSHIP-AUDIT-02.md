# Audio Session Cross-Component Ownership Audit 02

Date: 2026-12-10

## Scope

This is a source-level continuation of the first-stage audio coexistence work. It is not a device test and does not claim that background music coexistence is already verified.

Pinned app/Gecko baseline:
- Reynard: 0.24.3
- Gecko: 33d569888c777e03a147c8318550602589eca55d

## Implemented source behavior

The current overlay:
- opts the Gecko playback category into `AVAudioSessionCategoryOptionMixWithOthers`;
- also retains `MixWithOthers` when the aggregate cubeb stream requirements select `PlayAndRecord`;
- separates category configuration during stream setup from session activation at stream start;
- tracks active cubeb streams by stream identity, including playback and capture;
- activates only after a stream successfully configures;
- rolls back the acquired stream lease on start failures;
- releases on stop/destroy paths and deactivates only after the final tracked cubeb stream releases;
- requests `AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation` on final release;
- avoids activating the session during device enumeration and avoids reactivating it on resume when the cubeb registry is empty.

These are source invariants. They do not prove that iOS will preserve another app's music under every route, interruption, or capture configuration.

## Cross-component ownership gap

`AVAudioSession.sharedInstance()` is process-wide. The new `sActiveStreams` map accounts for cubeb stream owners only; it is not a process-wide lease registry for every native audio component in Reynard.

The pinned Reynard 0.24.3 tree contains `BackgroundAudioManager.swift`. It creates an `AVAudioEngine`, sets the shared session to `.playback` with `.mixWithOthers`, activates it, and its `stop()` method deactivates the same process-wide session. It also runs a two-second main-run-loop health-check timer while active.

The Reynard Xcode project uses a synchronized root group for the `Reynard` source directory, and `BackgroundAudioManager.swift` is not listed in that target's membership exceptions. It is therefore included in the app target's synchronized source membership. A source search of the pinned 0.24.3 tree found no call site for `BackgroundAudioManager`; its singleton is lazily initialized, so target membership alone does not mean it starts or owns the audio session at runtime.

`SystemMediaSession.swift` observes AVAudioSession interruption notifications and pauses/resumes Gecko media; it does not itself set the category or activate/deactivate the session.

Consequently, the current final-owner test means “last cubeb stream,” not necessarily “last audio-session user in the entire app.” The only additional native session owner identified in the app source is compiled into the target but has no confirmed invocation in the pinned source. If another integration invokes it, cubeb's final `setActive:NO` could deactivate a session that component still needs. Treat this as an unresolved integration risk, not as proof that the current app already has concurrent native owners.

Do not fix this by simply removing deactivation or by adding an unconditional retry loop. Either could leave the session active unnecessarily, delay other apps' audio resumption, or interfere with interruptions. The ownership contract must be explicit.

## Required next source checks

1. Search the complete pinned app tree and all linked targets for:
   - `AVAudioSession.sharedInstance()`
   - `setCategory`
   - `setActive`
   - `AVAudioEngine`
   - `AVPlayer` / native capture or voice-processing owners.
2. Confirm whether `BackgroundAudioManager` is compiled, linked, instantiated, or invoked in the shipped target.
3. Confirm whether any non-cubeb owner can overlap a cubeb playback/capture stream.
4. If multiple owners exist, introduce one shared lease/coordinator contract or make all other owners explicitly independent without allowing cubeb to deactivate their session.
5. Review interruption-began, interruption-ended, route-change, and media-services-reset paths against the same ownership model.
6. Verify category/mode/options on iOS 15 and 16, including Bluetooth, AirPlay, speaker, and voice-processing capture.

## Device acceptance matrix

Run on physical iOS 15 and iOS 16 devices with the same external music app and track:

| Case | Action | Required result |
|---|---|---|
| A | Start external music, then play web audio | External music continues; web audio is mixed rather than taking exclusive focus |
| B | Start web audio, then start external music | External music can start and both remain audible |
| C | Pause/stop web audio | External music is not interrupted during release |
| D | Background Reynard while web audio continues | Web audio continues where iOS background-audio policy permits; external music remains mixed |
| E | Background a silent live video page | No unnecessary cubeb session activation solely for silent video |
| F | Switch tabs while a web audio stream remains active | No duplicate acquire/release or transient interruption |
| G | Start and stop capture/voice processing | Correct route and capture behavior; no leaked session owner |
| H | Trigger an interruption and resume | Session is reconfigured and reactivated only while a live cubeb owner still exists |

Record the effective category, mode and options; interruption and route-change notifications; AudioUnit start/stop results; owner-count transitions; and whether the external app pauses, ducks, or resumes. Keep diagnostics aggregate and opt-in, not per audio callback.

## Stage-one exit criteria

Stage one remains **in progress** until:
- all process-wide AVAudioSession owners and call sites are accounted for;
- the cross-component ownership contract is safe;
- static lifecycle checks pass after the final source changes;
- the device matrix passes on iOS 15 and iOS 16;
- no audio interruption, drop, or background-switch stutter is observed in repeated runs.

No build or TIPA packaging is authorized by this audit.
