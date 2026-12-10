# iOS Audio Session Lifecycle Audit (Reynard 0.24.3)

Status: source audit in progress. No build or TIPA compilation is authorized until the lifecycle redesign and static validation are complete.

## Pinned source baseline

- Reynard tag: `0.24.3`
- Reynard commit: `7c091b9a7388bf3b7ae4a4809ce53cc02fb6d3d6`
- Gecko submodule: `mozilla-firefox/firefox`
- Gecko submodule commit: `33d569888c777e03a147c8318550602589eca55d`
- The iOS libcubeb implementation is introduced by Reynard's own patch series:
  - `patches/media/libcubeb/src/cubeb_audiounit_ios.mm.patch`
  - `patches/media/libcubeb/src/cubeb_audiounit.cpp.patch`

The Gecko submodule's unpatched `media/libcubeb/src/cubeb_audiounit.cpp` is not the complete iOS implementation. Audit and edits must target the post-patch source produced by Reynard's patch application step.

## Confirmed lifecycle defects

1. **Activation during stream setup**
   - `audiounit_setup_stream()` calls `cubeb_ios_activate_audio_session(stm, has_input(stm), ...)`.
   - Setup runs during stream initialization and again during route/context reconfiguration.
   - Therefore an output stream can activate AVAudioSession before `cubeb_stream_start()` begins playback.

2. **Activation repeated at start without identifying the stream**
   - `audiounit_stream_start_internal()` calls `cubeb_ios_activate_audio_session(nullptr, false, false, 0)`.
   - Playback streams are not registered in a shared active-stream set. The helper cannot determine whether another output stream is still running.

3. **Stop does not release the playback session**
   - `audiounit_stream_stop_internal()` stops AudioUnits and handles voice/output sharing, but does not release an output stream's AVAudioSession ownership.
   - It has early-return branches (suspended streams and shared-output unregister) that must be handled explicitly in any teardown design.

4. **The current release function does not deactivate**
   - `cubeb_ios_release_audio_session()` removes an entry from `sRecordingStreams`, then calls `cubeb_ios_activate_audio_session(nullptr, false, false, 0)`.
   - That helper configures the playback category and calls `setActive:YES`; it does not call `setActive:NO`.
   - The C++ caller invokes release only for input streams during stream destruction, not for ordinary output streams or at stop.

5. **Device enumeration also activates the session**
   - The iOS `audiounit_enumerate_devices()` path calls `cubeb_ios_activate_audio_session(nullptr, type & CUBEB_DEVICE_TYPE_INPUT, false, 0)`.
   - The path has no matching release/deactivation. It must be included in the audit so enumeration cannot leave an otherwise idle session active.

## Required redesign constraints

- Separate category/mode/preferred-route configuration from actual session activation.
- Do not activate AVAudioSession during stream creation or setup.
- Activate only when a stream is about to start real I/O.
- Track all active playback and recording streams by stream identity; registration/removal must be idempotent.
- Do not deactivate while any stream is still active.
- When the last active stream stops, deactivate with the appropriate notification to other audio apps.
- Ensure failed starts, stop, drain, interruption, route reconfiguration, media-services reset, and destruction all balance stream registration.
- Preserve recording/voice-processing category and mode behavior, Bluetooth/AirPlay routing, preferred output channels, interruption recovery, and shared AudioUnit output behavior.
- Device enumeration must not leave an active audio session behind.
- Preserve the validated #40 heat optimization and all unrelated overlay patches.

## Validation gate (before any build)

- Reconstruct the exact post-upstream-patch files in CI order.
- Review every call site of `cubeb_ios_activate_audio_session`, `cubeb_ios_release_audio_session`, `cubeb_ios_resume_audio_session`, and every `audiounit_stream_*internal` transition.
- Verify balanced activation ownership across success, failure, stop, drain, interruption, route changes, reset, and destruction.
- Add source-level checks that reject activation from setup/enumeration and reject missing release paths.
- Run patch-application and static validation only. Do not start Gecko/Xcode/TIPA compilation until the audit and implementation pass.
