# iOS Cubeb Route-Change and Multi-Context Reconfiguration Audit 08

Date: 2026-12-11

## Scope and correction

This revision corrects the previous version of this audit against the current
branch HEAD, including the actual lifecycle generator and iOS listener patch.
The previous version incorrectly described the listener map as one entry per
cubeb context, stated that the route snapshot omitted category/mode/options,
and described setup-time session mutation that the current generator removes.
Those statements must not be used as implementation requirements.

## Confirmed listener topology

The iOS patch stores listeners in the process-wide
`sAudioSessionListeners` map keyed by the opaque listener context pointer.
The current generator passes `*stream` to
`cubeb_ios_add_audio_session_listener()`, and passes the same stream pointer
to `cubeb_ios_remove_audio_session_listener()`. Therefore the effective
listener identity is one cubeb stream, not one cubeb context.

Each listener stores the owning context's `serial_queue`. A process-wide
notification observer iterates the listener map and asynchronously dispatches
the callback to each listener's queue. Streams belonging to one cubeb context
therefore enqueue their callbacks on the same serial queue; streams belonging
to different contexts can process callbacks concurrently on different queues.

The generated route callback calls
`cubeb_ios_update_audio_route(stream)`. The route snapshot is stored per
listener, so one route notification can be accepted independently by each
stream listener. The callback then invokes
`audiounit_reinit_stream(stream, DEV_INPUT | DEV_OUTPUT)` directly on the
owning context queue. The stream-level atomic `reinit_pending` flag suppresses
overlapping notifications for the same stream. Do not replace this with one
global route snapshot: the first listener to update such a snapshot could
otherwise prevent other streams or contexts from rebuilding.

This topology does not establish a process-wide AudioUnit transaction.
Per-context serial queues serialize work only within their own context.
Different contexts can still rebuild their AudioUnits concurrently while
sharing the process-wide `AVAudioSession`.

## Route snapshot contents

The current `cubeb_ios_audio_configuration()` snapshot includes:

- current input and output port UIDs and selected data-source IDs;
- session sample rate and I/O buffer duration;
- input and output channel counts;
- AVAudioSession category and mode;
- category options;
- preferred input UID; and
- preferred output channel count.

The current validator already asserts the presence of the category, mode,
category options, preferred input UID, and preferred output channel count.
The earlier claim that these policy fields were absent was incorrect.

## Setup/start ordering in the current generator

The current `tools/apply-audio-session-lifecycle.py` explicitly removes
AVAudioSession category/activation mutation from
`audiounit_setup_stream()`. Setup creates and configures route-dependent
AudioUnits and converters without acquiring the process-wide session lease.

The generated `audiounit_stream_start_internal()` acquires/configures the
AVAudioSession lease later, immediately before starting the AudioUnits. This
leaves an important unresolved ordering problem: AudioUnit hardware formats
and resamplers may already have been created against the route observed during
setup, while the start-time acquire can still change category, mode, options,
or preferred output channels. The current lease registry does not by itself
rebuild those already-created units after a start-time policy transition.

Do not restore session mutation to setup as a quick fix. That would again let
a stopped or merely prepared stream mutate process-wide session policy. The
required fix is a complete prepare/start transaction that establishes the
final session/route before route-dependent AudioUnit creation, or safely
rebuilds all affected units when a start-time transition is unavoidable.

## Remaining cross-context risk

The active and reconfiguring lease maps preserve aggregate stream requirements
while an individual stream is rebuilt. They do not serialize the complete
sequence of session-policy reconciliation, route settlement, AudioUnit
creation/configuration, converter construction, initialization, start, and
lease publication across all cubeb contexts.

The Objective-C synchronized sections serialize individual AVAudioSession
helper operations. They do not cover the complete AudioUnit transaction.
Independent context queues can therefore observe different points in a
process-wide route transition. A process-wide coordinator is still required.

A coordinator must not synchronously wait for a context queue while holding a
lock that the context callback or stream teardown needs. The existing
listener-removal-before-serial-queue-barrier ordering must remain safe. Never
hold coordinator/session locks across real-time audio callbacks.

## Implementation constraints

1. Distinguish prepared, running, stopped, suspended, reconfiguring, and
   destroyed streams. Only running streams contribute active session
   requirements.
2. Establish category/mode/options, preferred input/output policy, and the
   resulting route before building route-dependent AudioUnits and resamplers.
3. If a transition invalidates existing running streams, rebuild every
   affected stream under one process-wide transaction, or explicitly defer or
   reject the transition. Do not silently leave stale hardware formats.
4. Preserve per-stream listener lifetime protection and per-context queue
   serialization; do not collapse listeners using one global route snapshot.
5. Serialize cross-context route transactions without queue-lock inversion.
6. Roll back partially started units and session leases on every failure path.
7. Keep device enumeration non-activating and keep native/background audio
   mixing behavior intact.

## Status

- Per-stream listener topology: confirmed from current generator and patch.
- Per-stream route snapshot includes session policy fields: confirmed.
- Setup-time AVAudioSession mutation: removed by current generator.
- Start-time route-dependent AudioUnit ordering: unresolved.
- Process-wide cross-context AudioUnit transaction: unresolved.
- Physical iOS 15/16 background-music acceptance tests: not performed.

No compilation, TIPA packaging, or physical-device performance test was
performed by this audit.
