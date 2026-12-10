# iOS Audio Session Lifecycle Redesign Plan

Target: Reynard 0.24.3 / Gecko commit `33d569888c777e03a147c8318550602589eca55d`.

Status: design/audit only. This document does not authorize Gecko, Xcode, or TIPA compilation.

## Source-of-truth patch order

The iOS libcubeb implementation is introduced by the upstream Reynard 0.24.3 patches:

- `patches/media/libcubeb/src/cubeb_audiounit_ios.mm.patch`
- `patches/media/libcubeb/src/cubeb_audiounit.cpp.patch`

The follow-up lifecycle change must be applied after both patches, against their resulting source. Do not edit the unpatched Gecko submodule files as if they contained the iOS implementation.

## Additional confirmed defects in the upstream patch series

1. **Recording ownership is registered during setup, not playback start.** `audiounit_setup_stream()` calls `cubeb_ios_activate_audio_session(stm, has_input(stm), ...)`. For recording streams this inserts the stream into `sRecordingStreams` before I/O starts. Setup also runs during route/context reconfiguration, so configuration and active ownership are conflated.
2. **Playback start uses no stream identity.** `audiounit_stream_start_internal()` calls `cubeb_ios_activate_audio_session(nullptr, false, false, 0)`. Ordinary output streams are therefore not represented in `sRecordingStreams`, and the helper cannot know when the final playback stream ends.
3. **Stop does not release session ownership.** `audiounit_stream_stop_internal()` stops AudioUnits and restores shared output, but never removes the stream from session ownership or deactivates the session.
4. **Stop has early returns.** Suspended streams, output streams removed by `audiounit_unregister_output()`, and voice-processing streams whose input unit is not initialized return before common teardown. A release added only at the bottom would still leak ownership on these paths.
5. **Destroy releases only input streams.** `audiounit_stream_destroy_internal()` calls `cubeb_ios_release_audio_session(stm)` only under `has_input(stm)`; ordinary playback streams are not released.
6. **Release is not a release operation.** `cubeb_ios_release_audio_session()` erases the recording map entry and calls `cubeb_ios_activate_audio_session(nullptr, false, false, 0)`. That helper configures playback and calls `setActive:YES`; there is no `setActive:NO`.
7. **Device enumeration activates the session.** The iOS `audiounit_enumerate_devices()` path calls the activation helper with a null stream and does not balance it.
8. **Resume can activate with no live streams.** `cubeb_ios_resume_audio_session()` unconditionally calls `setActive:YES`; recovery must instead consult logical active-stream ownership.
9. **Callback-driven stop shares the same teardown gap.** `audiounit_stop_and_notify_from_callback()` dispatches `audiounit_stream_stop_internal()` to the serial queue for drain/error completion. Correct release must therefore be centralized in the common stop transition and remain idempotent when destroy follows.

## Required ownership model

Use one synchronized registry keyed by `cubeb_stream*` for streams that have successfully entered the started-I/O state. Each entry must retain the stream's recording and voice-processing requirements (and any category-affecting configuration needed to recompute the session). Do not use a separate recording-only registry as the authority for whether the session is active.

The registry is a logical ownership set, not a count:
- Insert is idempotent for the same stream.
- Remove is idempotent for the same stream.
- A failed start rolls back its insertion.
- A stop, drain completion, callback error, explicit destruction, and teardown all remove ownership.
- Reconfiguration may stop and restart streams; each transition must preserve a balanced remove/insert pair or explicitly retain ownership while the stream remains logically started.
- Interruption does not create new ownership. Resume may reactivate only when the registry still contains logically started streams.

## Required API separation

Split the current helper responsibilities:

1. **Configure** category, mode, category options, preferred input, and preferred output channels without calling `setActive:YES`. Setup and route reconfiguration may call this configuration path.
2. **Acquire/start** accepts the actual stream identity. It configures the category for the union of active stream requirements, activates the shared session, then registers ownership only when the activation/start transition can be committed safely. If AudioUnit start or shared-output setup fails, rollback the stream and deactivate only if the registry becomes empty.
3. **Release/stop** removes the exact stream identity. If other streams remain, keep the shared session active and recompute category requirements as needed. If the registry becomes empty, call `setActive:NO` with `AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation`. A failed deactivation must be logged/handled without resurrecting a phantom stream owner.
4. **Resume** reapplies category/configuration after media-services reset and activates only if at least one logical stream remains active. An interruption with no active owners must not cause activation.

Do not add `AVAudioSessionCategoryOptionMixWithOthers` as part of this lifecycle fix. The previous experimental mix patch was reverted; this task is to correct ownership and deactivation while preserving the current category/options behavior.

## Transition coverage matrix

| Transition | Required ownership result |
| --- | --- |
| Stream setup / route setup | No active ownership; no activation |
| Successful playback start | One owner for that playback stream |
| Successful recording / duplex start | One owner with recording/voice requirements |
| Repeated start or repeated release | No duplicate owner or underflow |
| AudioUnit start failure | Roll back this stream; retain other owners |
| Shared output converter failure | Roll back this stream; restore already-running outputs |
| Explicit stop | Remove this stream on every branch |
| Drain completion / callback error | Serial-queue stop removes this stream |
| Stop while suspended | Remove/retain according to explicit logical-start state; never leak |
| Output unregister early return | Remove this stream before returning |
| Voice-processing uninitialized early return | Remove this stream before returning |
| Destroy after stop or callback shutdown | Idempotent release, no stale pointer |
| Route reconfiguration | No setup-time activation; active streams resume with balanced ownership |
| Interruption begin/end | Preserve logical owners; resume only if owners remain and system permits |
| Media-services reset | Reapply configuration; reactivate only for retained logical owners |
| Device enumeration | Must not activate or leave session active |

## Concurrency and lifecycle requirements

- Protect the registry and all shared `AVAudioSession` category/activation operations under the existing `@synchronized([AVAudioSession class])` boundary or one equivalent lock; never mix unsynchronized reads with synchronized writes.
- Do not hold the session lock while invoking client callbacks or waiting on AudioUnit I/O.
- Avoid lock-order inversion between the context mutex, stream mutex, output mutex, and AVAudioSession lock.
- Ensure callbacks cannot remove a stream after its memory is freed; the existing serial-queue teardown ordering must remain authoritative.
- Avoid stopping an AudioUnit from its own I/O callback; retain the existing serial-queue handoff.
- Preserve recording category/mode, voice-processing behavior, Bluetooth HFP/A2DP, AirPlay, preferred channels/input, interruptions, media-services reset, and shared AudioUnit output mixing.
- Preserve the previously validated #40 heat optimization and all unrelated overlay patches. Do not reintroduce the reverted MixWithOthers experiment.

## Static validation gates (before any build)

1. Reconstruct the exact pinned upstream source and apply the upstream iOS patches in CI order.
2. Apply the lifecycle follow-up patch to the post-upstream-patch files.
3. Verify there are no activation calls from stream setup or device enumeration.
4. Verify all activation calls use a real stream identity; only explicit recovery may operate on the shared session, and only when owners remain.
5. Verify every successful start has exactly one idempotent release path covering normal stop, all early returns, drain, callback error, failed start, and destroy.
6. Verify final-owner removal is the only path that deactivates; verify non-final removal cannot deactivate.
7. Verify interruption/reset recovery cannot activate an empty registry.
8. Run patch-application checks and source-level assertions for all invariants.
9. Review the full diff against the pinned upstream source and confirm the #40 thermal optimization and unrelated overlays are unchanged.

Only after every gate passes may a separate explicit decision authorize Gecko/Xcode/TIPA compilation.
