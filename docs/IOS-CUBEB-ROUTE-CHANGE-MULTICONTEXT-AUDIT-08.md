# iOS Cubeb Route-Change and Multi-Context Reconfiguration Audit 08

Date: 2026-12-10

## Scope

This audit traces the iOS route/interruption notification fan-out and the
context-level reconfiguration code in the Reynard 0.24.3 cubeb patches. It
extends Audit 07 by checking what happens when a process owns more than one
cubeb context and when a context contains both active and stopped streams.

## Confirmed control flow

### Process-wide notification registry, context-local work

The iOS AudioSession patch installs notification observers once with
`dispatch_once`. A process-wide `sAudioSessionListeners` map stores one
listener per cubeb context, including that context's serial queue and route,
interruption, and media-services-reset callbacks.

On a route notification, the observer iterates the listener map while holding
`@synchronized([AVAudioSession class])`, then dispatches each context's route
callback asynchronously to that context's own serial queue. This avoids
performing AudioUnit reconfiguration inside the notification callback, but it
does not create one process-wide reconfiguration transaction.

### Route callback reconfigures only its own context

`audiounit_handle_route_change()` takes the current context mutex, updates
that context's input/output device snapshots, and calls
`audiounit_reconfigure_context(context)` when the route/format snapshot has
changed.

`audiounit_reconfigure_context()` asserts that the current context mutex is
already held. It stops the streams in that context, closes their AudioUnits,
re-runs `audiounit_setup_stream()` for each non-destroying stream, then
restarts streams that are not shutdown or suspended. A different cubeb
context is processed independently on its own serial queue and mutex.

Consequently, a single AVAudioSession route change fans out into multiple
independent context transactions. The session helper's short synchronized
sections serialize individual Objective-C calls, not the whole set of
context rebuilds. A context can therefore rebuild its AudioUnits while
another context is still using AudioUnits built against the previous
process-wide route.

### Reconfiguration includes stopped streams

The setup loop skips `destroy_pending` streams but does not skip
`shutdown` streams. It calls `audiounit_setup_stream()` for stopped streams
too; only the later restart loop skips shutdown streams.

The lifecycle transformation changes setup to call
`cubeb_ios_configure_audio_session()`. That helper adds the setup stream as a
temporary candidate when computing category requirements, even though the
stream has not acquired active ownership. A stopped capture stream can thus
cause setup to request PlayAndRecord while it remains stopped. This is a
process-wide category mutation initiated by rebuilding an inactive stream.

### Route snapshot does not include category/mode/options

The iOS patch's `cubeb_ios_audio_configuration()` snapshot records current
input/output port UID and selected data-source IDs, sample rate,
I/O-buffer duration, and input/output channel counts. It does not include
AVAudioSession category, mode, or category options.

`cubeb_ios_update_audio_route()` compares only that snapshot. A category,
mode, or options change that leaves those recorded route/format values
unchanged is not itself detected as a configuration change by this function.
This matters because the lifecycle setup helper can change category/mode/
options without committing a stream owner or necessarily changing the
snapshot fields.

## Additional risks

1. **Cross-context stale AudioUnits:** each context is rebuilt separately,
   while AVAudioSession is process-wide. One context's route/category mutation
   can invalidate another context's assumptions before that context rebuilds.
2. **Inactive-stream category mutation:** stopped streams are re-created and
   setup can apply their requirements even though they are not started.
3. **Snapshot blind spot:** category/mode/options are omitted from the
   configuration generation/snapshot, so category-only transitions can evade
   the route-change comparison.
4. **Listener lifetime:** callbacks capture raw context pointers and are
   dispatched asynchronously. Listener removal and context destruction must
   be checked for queued callbacks that outlive the context; this audit has not
   yet proven that the serial-queue/lifetime protocol closes that race.
5. **Callback lock ordering:** notification dispatch releases the global
   synchronized section before the context callback runs, which avoids one
   obvious nested-lock path. However, reconfiguration later enters the
   session helper while holding a context mutex. Any future process-wide
   coordinator must not synchronously acquire context mutexes in the opposite
   order.

## Design constraints

- A process-wide coordinator must own category/mode/options, preferred input,
  preferred output channels, and route generation across every cubeb context.
- It must snapshot all active stream requirements and distinguish prepared,
  running, stopped, suspended, and destroyed streams.
- A category/route transition must either rebuild every affected active stream
  before publishing the new generation, or explicitly defer/reject the
  conflicting stream. Rebuilding only the context that received a notification
  is insufficient when other contexts share AVAudioSession.
- Stopped streams must not contribute to active session requirements merely
  because their AudioUnits are being prepared for a future start.
- The route generation must include category, mode, options, preferred input,
  actual current route, sample rate, buffer duration, and channel counts.
- Async callbacks must retain a safe context lifetime or be invalidated before
  context destruction; do not rely on raw pointers surviving dispatch.
- Never wait for a route notification while holding a lock required by the
  notification/reconfiguration path. Keep all AudioUnit stop/start work off
  the real-time callback.

## Next inspection

Before implementation, inspect listener removal/context destruction ordering,
stream registration/removal from `context->streams`, and all public cubeb
start/stop/init/destroy lock orders. Then specify a coordinator state machine
and static tests for cross-context, stopped-stream, and callback-lifetime
cases.

No runtime source behavior was changed by this audit. No compilation, TIPA
packaging, or physical-device test was performed.
