# Preferred Input Selection and Device Enumeration Audit 05

Date: 2026-12-10

## Scope

This audit follows the setup-time route mutation identified in Audit 03 and
the AudioUnit format dependency confirmed in Audit 04. It inspects the pinned
Reynard 0.24.3 iOS cubeb patch series and the current guarded lifecycle
transformation.

## Finding A: preferred-input selection still runs during setup

The pinned Reynard patch adds this sequence near the beginning of
`audiounit_setup_stream()`:

1. Configure/activate the shared AVAudioSession for the candidate stream.
2. Derive an input device token from `stm->input_device.id`, or leave it null
   when no explicit device is selected.
3. Call `cubeb_ios_set_preferred_input(input_device)` for every input stream.
4. Only afterward create the AudioUnits and configure their hardware formats.

The lifecycle transformation changes step 1 from activation to non-activating
configuration, but it does not move or remove step 3.

The implementation of `cubeb_ios_set_preferred_input()` calls
`-[AVAudioSession setPreferredInput:error:]` when the requested preferred
input differs from the current preferred input. It is not protected by the
same `@synchronized([AVAudioSession class])` block used by the category helper.
Setting a preferred input can cause an input route change; the iOS backend
observes route-change notifications and schedules context reconfiguration.

Consequences:

- Merely constructing a capture stream can change the process-wide input
  route before the stream starts.
- Passing a null device token can clear a previously selected preferred input
  when the current preferred input is non-null.
- Multiple capture streams with different requested input devices can
  repeatedly overwrite the one process-wide preferred input.
- The preferred-input mutation is not covered by the session helper's lock,
  and it is not held atomically together with AudioUnit creation/configuration.

This is a source-level route-mutation risk. The exact audible effect depends on
the device, current route, and active streams; it has not been measured.

## Finding B: route reconfiguration is per cubeb context, while AVAudioSession is process-wide

The iOS backend stores streams in each `cubeb` context and uses that
context's mutex and serial queue to stop, close, recreate, and restart its
streams after route changes. The listener registry and AVAudioSession itself
are process-wide.

The lifecycle helper also uses a process-wide static stream registry, but the
existing context reconfiguration transaction does not hold one global lock
across all contexts from category/input selection through every AudioUnit
recreation. The AVAudioSession synchronization blocks protect individual
helper operations, not the entire route transition.

The implementation therefore needs an explicit process-wide transition
coordinator if multiple cubeb contexts can coexist. A per-context mutex alone
does not establish process-wide atomicity.

## Finding C: device enumeration needs a compatibility check

The guarded transformation removes the old
`cubeb_ios_activate_audio_session(...)` call from
`audiounit_enumerate_devices()`. This correctly avoids activating audio
merely to enumerate devices.

However, input enumeration then reads `AVAudioSession.availableInputs`
without first ensuring an input-capable category. The helper's separate
input-device snapshot explicitly treats input availability as meaningful only
for PlayAndRecord, Record, or MultiRoute categories. The current source-only
validator checks that enumeration does not activate the session, but does not
prove that input enumeration still returns the available microphones while
the app is in Playback category.

Do not reintroduce unconditional activation just to fix this. Verify the
supported iOS behavior and design a non-disruptive capability query or an
explicit user-initiated capture preparation path. Preserve input-device
enumeration and selection as functional requirements.

## Required implementation policy

The start transaction must include, in a defined order:

1. Acquire a process-wide AVAudioSession transition coordinator.
2. Snapshot the prior category, mode, options, preferred input, and relevant
   route/format state.
3. Determine the aggregate requirements of all running streams plus the
   candidate stream.
4. Apply category/mode/options and preferred-input changes only when required
   by a stream that is actually starting.
5. Wait for/observe the resulting route state before creating or rebuilding
   AudioUnits.
6. Read final hardware sample rates and channel layouts, then create the
   resampler and initialize/start the AudioUnits.
7. Commit the stream lease only after successful start.
8. On failure, unwind partial AudioUnit state and restore the previous
   process-wide session/route configuration where safe, without releasing
   other streams' leases.

Route-change notifications, interruption recovery, media-services reset,
stream start/stop, and preferred-input changes must all use the same
coordinator. No AVAudioSession call should be made from the real-time audio
callback.

## Decision

Do not yet move only `setPreferredInput` or only category configuration.
The AudioUnit/route transaction must be designed as one unit. Before code
changes, confirm the supported multi-context model and input enumeration
behavior on iOS 15 and iOS 16.

No runtime source behavior was changed by this audit. No compilation, TIPA
packaging, or physical-device test was performed.
