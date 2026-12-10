# AudioUnit Initialization and Route Dependency Audit 04

Date: 2026-12-10

## Scope

This audit continues the unresolved setup-versus-start question in
`AUDIO-SESSION-SETUP-VS-START-RECONFIGURATION-AUDIT-03.md`. It checks the
pinned Firefox source used by Reynard 0.24.3
(`FIREFOX_161_0_1_RELEASE`) and the guarded lifecycle transformation.

## Confirmed AudioUnit dependency

In `media/libcubeb/src/cubeb_audiounit.cpp`, the pinned
`audiounit_setup_stream()` sequence is:

1. Create the input and/or output AudioUnit.
2. Configure input and output.
3. Build the resampler using the device-side formats.
4. Initialize the AudioUnits.

The configuration routines query the actual device-side format from the
created AudioUnits:

- `audiounit_configure_input()` reads
  `kAudioUnitProperty_StreamFormat` from the input unit, stores
  `input_hw_rate`, and configures the input unit using that hardware rate.
- `audiounit_configure_output()` reads the output unit's hardware format,
  stores `output_hw_rate`, and uses that rate when the requested output rate
  is uncommon. It also derives channel layout/remixing from the device format.
- The resampler is then constructed from these device-side rates and the
  requested stream rate.

The iOS compile-fix patch's `audiounit_get_preferred_sample_rate()` fallback
returns 44100; it is not a live route/sample-rate query. The actual rates used
for stream configuration come from the AudioUnit properties above.

This means category/route configuration cannot simply be removed from setup
while keeping the existing create/configure sequence unchanged. If a category
transition changes the route or hardware rate, AudioUnits configured against
the old route can have stale formats.

## Concurrency boundary

The upstream setup routine asserts ownership of the individual stream mutex.
The lifecycle transformation wraps AVAudioSession category/mode/options and
preferred-output-channel mutation in `@synchronized([AVAudioSession class])`,
but that synchronized scope ends when the helper returns. It does not cover
the subsequent AudioUnit creation, device-format queries, resampler creation,
or AudioUnit initialization.

Therefore the session helper serializes its own mutations, but it does not by
itself serialize a process-wide route transition with all streams' AudioUnit
setup/reconfiguration. Two streams have distinct stream mutexes. A design
that moves category changes to start must account for this gap rather than
assuming the per-stream mutex or the AVAudioSession helper lock provides
cross-stream atomicity.

## Safe design constraints

The next implementation must preserve all of these properties:

1. Playback setup while playback is already active must not needlessly change
   category, mode, options, preferred channels, or route.
2. A capture/voice-processing stream must not change the process-wide session
   merely because its object is being constructed and may never start.
3. If capture start requires a category/route transition, that transition must
   be coordinated with every live AudioUnit whose hardware format may change.
4. Device-side rates and channel layouts must be read only after the final
   route/category is established; resamplers must be built from those final
   formats.
5. If transition or AudioUnit reconfiguration fails, restore a coherent prior
   session/stream state and release only the failed stream's ownership.
6. Route changes, interruptions, and media-services resets must enter the same
   serialized reconfiguration policy; they must not race normal start/stop.

## Candidate architecture to evaluate

A two-phase stream lifecycle is the most promising direction, but is not yet
approved for implementation:

- **Prepare:** validate parameters and allocate non-route-dependent state;
  avoid mutating the shared AVAudioSession and avoid creating/configuring
  AudioUnits whose format depends on the current route.
- **Start transaction:** acquire a process-wide audio-configuration lock;
  compute the desired session from all running streams plus the requested
  stream; apply any required category/mode/options transition; establish the
  resulting route; create/configure AudioUnits and resamplers against that
  route; initialize and start the units; then commit the stream lease.
- **Rollback:** if any step fails, stop/uninitialize partially started units,
  restore the previous session configuration where safe, and leave existing
  stream leases intact.
- **Live transition:** if a category change affects already-running streams,
  quiesce and reconfigure those streams under the same transaction. If the
  platform cannot guarantee a gap-free transition, document that limitation
  and avoid claiming seamless capture/playback coexistence.

This architecture may require moving more than the AVAudioSession call: the
AudioUnit creation/configuration and resampler construction may need to move
from setup to start, or be rebuilt transactionally on route changes. That is a
larger cubeb change and must be validated against all current playback,
capture, voice-processing, and route-change paths before landing.

## Decision

Do not yet move the existing category call later by itself. Do not remove
setup-time configuration, and do not reject all capture setup while playback
is active. The required AudioUnit/route transaction has not been implemented
or validated.

No runtime source behavior was changed by this audit. No compilation, TIPA
packaging, or physical-device performance test was performed.
