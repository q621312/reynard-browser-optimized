# iOS Cubeb Session, Route, and AudioUnit Transaction Audit 07

Date: 2026-12-10

## Scope

This audit follows the source-only lifecycle transformation in
`tools/apply-audio-session-lifecycle.py` and the iOS cubeb setup path after
the pinned Reynard 0.24.3 / Gecko patch series. It focuses on whether delayed
session activation also makes route-dependent AudioUnit construction safe.

## Findings

### 1. The current setup helper is not side-effect-free

The transformation changes `audiounit_setup_stream()` from calling the old
activation helper to calling `cubeb_ios_configure_audio_session()`. This
avoids `setActive:YES` during setup, but the new configure helper still calls
`setCategory:mode:options:error:` when the process-wide category, mode, or
options differ. It may also call
`setPreferredOutputNumberOfChannels:error:`.

Therefore setup can still mutate process-wide AVAudioSession configuration
before a stream is started. “No activation during setup” is true; “no
process-wide session or route configuration during setup” is not.

The helper includes the not-yet-started stream as a temporary candidate but
does not register it in `sActiveStreams`. A capture stream being prepared
while playback is active can consequently select PlayAndRecord during setup,
even though the capture stream has not acquired ownership. The existing
playback AudioUnits are not transactionally quiesced and rebuilt around that
category transition.

### 2. Preferred-input selection remains outside the session lock

The pinned iOS cubeb setup path calls
`cubeb_ios_set_preferred_input(input_device)` for each input stream before
creating/configuring its AudioUnits. A missing explicit input-device token
can result in a null requested device; the helper may then clear a previously
selected preferred input when it differs from the current selection.

This operation is not covered by the `@synchronized([AVAudioSession class])`
scope in the lifecycle transformer. It can mutate the process-wide input
route while another cubeb context is setting up or running streams.

### 3. Route-derived AudioUnit state is built before start-time acquire

The setup path reads device-side hardware formats, configures input/output
AudioUnits, creates converters/resamplers, and initializes the units. These
values depend on the route and hardware format that exist during setup.

The transformed start path calls `cubeb_ios_acquire_audio_session()` later.
That helper may change category/mode/options and preferred output channel
count, then activate the session. It does not rebuild the already-created
AudioUnits, refresh hardware formats, or recreate converters after a route
change.

This leaves a concrete stale-configuration window: the route or category can
change after route-dependent AudioUnit state was constructed but before or
during start. The lifecycle validator currently checks ownership and
activation placement, but does not check this ordering invariant.

### 4. The lock does not cover the complete route transaction

The Objective-C synchronized blocks serialize individual configure/acquire/
release helper calls. They do not cover the complete sequence:

1. choose or clear preferred input;
2. set category, mode, options, and preferred output channels;
3. observe the settled input/output route and hardware formats;
4. create and configure AudioUnits;
5. create route-dependent converters/resamplers;
6. initialize and start AudioUnits;
7. publish the stream as fully started.

The lock is therefore not a process-wide AudioUnit/route coordinator. Per-
context cubeb mutexes cannot serialize AVAudioSession mutations across
multiple cubeb contexts.

### 5. Route-change handling is context-local, not process-wide

The iOS backend route-change path reconfigures streams through the owning
cubeb context's synchronization/serial-queue machinery. AVAudioSession and
the preferred-input route are process-wide. Two contexts can therefore have
independent reconfiguration work that observes or changes the same global
session state.

A process-wide coordinator must account for all contexts, but must not wait
synchronously for a route-change notification while holding a lock needed by
the notification/reconfiguration path. That would introduce a deadlock risk.
The exact callback and queue ordering must be mapped before implementation.

## Required architecture before changing runtime code

A safe design needs an explicit prepare/start split and one process-wide
transaction owner.

- **Prepare:** allocate stream-owned objects that do not depend on the current
  AVAudioSession route. Do not set category, preferred input/output, or build
  route-dependent AudioUnits/converters here.
- **Start transaction:** serialize session requirements across contexts;
  reconcile the aggregate requirements of already-running streams plus the
  candidate; apply category/mode/options and explicit input/output policy;
  establish the resulting route; then read actual hardware formats and build
  AudioUnits/converters against that route; initialize/start; only then commit
  the stream's active ownership.
- **Category/route conflict:** if a new stream requires a materially different
  category or route, quiesce and reconfigure every affected running stream
  under the coordinator, or reject/defer the transition with a documented
  error. Do not silently leave old AudioUnits configured for a previous route.
- **Rollback:** if any step fails, stop/uninitialize partially started units,
  restore the previous session/route policy where possible, rebuild any
  streams whose configuration was invalidated, and leave the ownership
  registry consistent.
- **Route change/interruption:** route-change, interruption, and media-services
  reset events must enter the same process-wide state machine. Never perform
  blocking waits on the AudioUnit real-time callback.
- **Enumeration:** keep device enumeration non-activating. Verify input-device
  visibility on iOS 15/16 without reintroducing unconditional activation.

## Validator gaps to close

The current static validator should eventually assert all of the following:

- setup does not call a helper that mutates category, mode, options, preferred
  input, or preferred output;
- preferred-input selection is not performed for a null/implicit device unless
  the API contract explicitly requires clearing the selection;
- all route-dependent AudioUnit creation/configuration occurs after the
  serialized start transaction has established the final route;
- the route and hardware-format snapshot used to build converters is checked
  against the route generation at start;
- all contexts share one coordinator for session and route mutations;
- route-change and interruption callbacks cannot deadlock against the
  coordinator;
- a category change cannot leave existing active streams using stale formats.

## Decision

Do not add a process-wide lock around the current setup function as a quick
fix. That would serialize only the current unsafe sequence and could deadlock
with route-change callbacks; it would also fail to rebuild streams invalidated
by category or route changes.

No runtime source behavior was changed by this audit. No compilation, TIPA
packaging, or physical-device test was performed. The next implementation
step is to map the exact route-change callback/queue graph and all callers of
the preferred-input and AudioUnit setup helpers, then design the coordinator
against that graph.

## 2026-12-11 source-state correction

The earlier findings above describe an earlier lifecycle-generator state and
must not be read as the current branch behavior. The current
`tools/apply-audio-session-lifecycle.py` now removes the setup-time
`cubeb_ios_configure_audio_session()` call entirely. Its replacement comment
explicitly keeps process-wide AVAudioSession mutation out of
`audiounit_setup_stream()`. The current static validator also rejects
session configuration/acquisition from that setup function.

The unresolved ordering issue is now more specific: route-dependent AudioUnits
and converters are still constructed during stream setup, while
`cubeb_ios_acquire_audio_session()` is called later from
`audiounit_stream_start_internal()`, immediately before AudioUnit start. A
start-time category, mode, options, or preferred-channel transition can
therefore occur after the candidate stream's hardware formats and resampler
were derived. The current route lease registry preserves aggregate ownership;
it does not by itself rebuild the candidate's already-configured units or
coordinate all other contexts affected by that transition.

This correction does not make the transaction safe. It narrows the remaining
problem and rules out restoring setup-time session mutation as a workaround.
The next runtime change must establish the final process-wide route before
route-dependent AudioUnit setup, or implement a coordinated rebuild of every
affected stream across contexts with complete rollback.

No compilation, TIPA packaging, or physical-device test was performed.


## 2026-12-11 follow-up: stale start rejection and callback teardown ordering

Two additional source-level hazards were addressed in the lifecycle generator:

1. **Initial-start stale route commit:** the route snapshot commit helper now returns a boolean. If the candidate route changed while the stream was rebuilding its AudioUnit, the outer start transaction releases that stream's session lease and aborts instead of starting an AudioUnit whose route snapshot was rejected. The bounded retry remains queued on the owning Context queue; it does not synchronously wait for another Context.
2. **Error callback reentrancy:** the inline route-rebuild callback now clears `switching_device` and `reinit_pending` before invoking the client state callback on failure, and returns immediately afterward. A client callback may synchronously stop or destroy the stream, so touching the stream again after that callback would risk use-after-free.

The static validator has matching source invariants for both changes. These changes narrow two lifecycle hazards; they do not provide a process-wide AudioUnit transaction coordinator, do not guarantee recovery after the bounded retry budget is exhausted, and do not solve the earlier setup-time hardware-format ordering problem.

The generator and validator files were re-read from the branch after committing. The validator itself was not run, and no compilation, CI, TIPA packaging, or physical-device test was performed.


## 2026-12-11 follow-up: bind route acknowledgement to the exact rebuild epoch

A second race was found in the previous stale-commit guard: it compared the pending candidate with the current global generation after rebuild, but did not prove that the candidate being committed was the same generation used to construct the AudioUnit. A newer candidate could replace the pending snapshot while an older rebuild was still in flight; the older rebuild could then accidentally acknowledge the newer route.

The generator now carries an explicit generation token through each route transaction:

- `cubeb_ios_update_audio_route(context, &generation)` captures the pending route generation before rebuilding.
- The owning-queue rebuild callback receives that exact token.
- `cubeb_ios_commit_audio_route(context, expectedGeneration)` requires the pending candidate to belong to that token and requires the current process generation to still equal it.
- A late rebuild cannot clear a newer pending candidate; it clears pending state only when it owns that exact candidate.
- Initial stream start uses the same capture/rebuild/commit token sequence.
- Interruption and media-services-reset recovery also capture the post-resume route generation before rebuilding.

This closes the specific “older AudioUnit rebuild acknowledges newer route candidate” race at the snapshot-commit boundary. It still does not serialize AudioUnit rebuilds across different Contexts or guarantee all active streams are rebuilt atomically; that broader process-wide transaction coordinator remains outstanding.

The generator and validator were re-read after the changes. No static validator, CI, compilation, TIPA packaging, or physical-device test was run.
