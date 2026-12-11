# iOS Cubeb Process-Wide Audio Session Coordinator Design 09

Date: 2026-12-10

## Goal

Replace per-helper AVAudioSession synchronization and per-context route
rebuilds with one process-wide state machine. Preserve playback/capture
functionality, background music mixing, route changes, interruptions, and
multiple cubeb contexts without blocking AudioUnit real-time callbacks or
waiting synchronously for notifications.

This is a design artifact, not an implementation. It deliberately does not
introduce a lock around the existing setup function.

## Current invariants to preserve

- AudioUnit real-time callbacks remain bounded, allocation-free, and
  non-blocking.
- AVAudioSession is process-wide; cubeb contexts and their serial queues are
  not.
- Route-dependent AudioUnit formats, hardware rates, converters, and
  resamplers are built only after the intended category and input/output route
  have been applied and observed.
- Session activation is delayed until a stream is actually starting.
- Device enumeration does not activate the session.
- Existing playback streams are not silently left with stale AudioUnit formats
  when capture requirements change the category or route.
- A stopped or merely prepared stream does not contribute to active session
  requirements.
- Interruption and media-services-reset state is distinct from ordinary stop.

## Ownership model

The coordinator owns the process-wide logical session state:

- active stream registrations and each stream's playback/capture/voice
  requirements;
- stream state: prepared, starting, running, stopped, suspended, stopping,
  destroying;
- desired AVAudioSession category, mode, options, preferred input, and
  preferred output channel count;
- observed route snapshot and monotonically increasing route generation;
- interruption and media-services-reset generation;
- one in-flight transaction and its completion result.

Each cubeb context continues to own its stream objects and its context-local
serial queue. The coordinator must hold a safe context/stream lifetime token
or generation-checked registration while work is outstanding; raw pointers
must not outlive the existing queue-drain protocol.

## Asynchronous transaction model

Use a process-wide serial coordinator queue as the sole owner of logical
session transitions. It is a state machine, not a mutex held while waiting
for other queues.

1. **Request:** start, stop, route change, interruption, or reset submits an
   operation to the coordinator queue. Public synchronous cubeb calls may wait
   for the operation's completion only from a non-real-time caller and only
   after releasing context and stream mutexes.
2. **Snapshot:** the coordinator reads its stream registry and computes the
   aggregate requirements from running streams plus the candidate start. It
   excludes stopped, merely prepared, and destroying streams.
3. **Quiesce:** if the category or route must change, enqueue stop/close work
   on each affected context's serial queue. Each task takes only its own
   context/stream locks, performs no AVAudioSession mutation, and reports
   completion asynchronously to the coordinator.
4. **Configure:** after affected streams are quiesced, the coordinator applies
   category/mode/options, preferred input, and preferred output policy. It
   does not hold context mutexes while doing so.
5. **Observe:** read the actual current route, sample rate, I/O-buffer
   duration, channel counts, selected data sources, and effective category
   settings. Advance the route generation only after the observed snapshot is
   internally consistent. Do not block waiting for a route-change notification;
   route notifications are independent events that may complete or supersede
   this step.
6. **Build:** enqueue setup work for affected contexts. Setup creates/configures
   AudioUnits, reads hardware formats, and builds converters/resamplers against
   the committed route generation. It must not call setCategory,
   setPreferredInput, setPreferredOutputNumberOfChannels, or setActive.
7. **Start/commit:** once all required builds succeed, start the candidate and
   other previously running streams, then publish their running ownership.
   If any build/start fails, roll back the candidate and rebuild or stop any
   stream whose previous AudioUnit configuration was invalidated.
8. **Complete:** resolve the originating request and release the in-flight
   transaction. New route/interruption events are queued and reconciled against
   the latest observed generation.

The coordinator queue must never synchronously wait for a context serial queue
while holding a lock or while that context task can call back into the
coordinator. Use asynchronous fan-out plus completion aggregation. Avoid
semaphore waits on coordinator or context serial queues.

## Setup/start split

### Prepare

Stream initialization stores immutable stream parameters and registers the
stream as prepared. It does not mutate AVAudioSession, select an input route,
create route-dependent AudioUnits, or initialize them.

### Start

The coordinator applies the aggregate session requirements first. Only after
the actual route snapshot is established does context-local setup create
AudioUnits and derive hardware formats, channel layouts, resamplers, and
buffers. Start ownership is committed after successful AudioUnit start.

### Stop

Stopping a stream first stops its AudioUnits. The coordinator removes its
running requirement and recomputes the aggregate session policy. If the
category/route changes, remaining running streams are rebuilt before the new
generation is committed. The last active owner may deactivate the session
with NotifyOthersOnDeactivation.

### Route change / interruption / reset

All route, interruption, and media-services-reset notifications enter the
same coordinator state machine. Route changes increment an observed generation
and trigger one process-wide reconciliation, not independent category changes
from each context. Interruption suspends logical owners without treating them
as ordinary stopped streams. Media-services reset invalidates native units and
requires a full rebuild before owners resume.

## Lock and queue rules

- No AVAudioSession notification callback waits for a context queue.
- No context mutex is held while a public caller waits for coordinator
  completion.
- Context tasks never synchronously call the coordinator queue.
- The coordinator queue never holds a lock while waiting for context tasks.
- Context-local stream operations retain the established lock order:
  context mutex before stream mutex.
- The coordinator is the only code allowed to mutate AVAudioSession category,
  mode, options, preferred input/output, activation, and deactivation.
- AudioUnit stop/start and route-dependent construction never run on the
  real-time callback.
- Keep the existing listener removal and serial-queue drain behavior for safe
  context lifetime.

## Failure and rollback requirements

- Failure to apply a preferred input must not silently clear a previous
  explicit route.
- A null/implicit input token means “preserve system-selected input” unless the
  public API explicitly requests clearing it.
- If a route cannot be observed or a requested device disappears, use a
  documented fallback policy and rebuild against the actual route.
- If any AudioUnit/converter initialization fails, release partially created
  resources, keep stream ownership uncommitted, and restore a valid aggregate
  session configuration.
- Never reactivate an idle session during resume or enumeration.
- If a transaction is superseded by a newer route generation, discard stale
  build results and retry against the newest generation.

## Static validation required before implementation is considered complete

1. Setup contains no AVAudioSession mutation or preferred-input selection.
2. Only the coordinator mutates AVAudioSession.
3. Active requirements exclude prepared/stopped/destroying streams.
4. Every AudioUnit and converter stores the route generation used to build it.
5. Start checks the generation before publishing the stream as running.
6. Route change fan-out schedules one process-wide transaction.
7. Category transitions rebuild every affected running stream across contexts.
8. Stop/release recomputes the aggregate requirements and handles rollback.
9. Listener/context lifetime and queue barriers remain valid.
10. No synchronous cross-queue wait can form a coordinator/context cycle.
11. iOS 15 and iOS 16 compile-time API availability is respected.
12. Enumeration remains non-activating and input-device visibility is tested.

## Implementation sequence

A. Add coordinator types and unit-testable aggregate-requirement/snapshot logic.
B. Register stream states and move session mutations behind the coordinator.
C. Split route-independent prepare from route-dependent AudioUnit setup.
D. Replace per-context route reconfiguration with coordinator fan-out.
E. Add static validators and fault-injection tests for every transaction step.
F. Run source-only validation; do not package a TIPA yet.
G. After all source audits and validation pass, perform one formal TIPA build.
H. Validate audio coexistence, route changes, capture, interruptions, memory,
   power, and thermals on physical iOS 15/16 devices.

No runtime source behavior was changed by this design document.

## 2026-12-11 pinned-source call-graph confirmation

The upstream Gecko submodule pinned by the Reynard source checkout is
`mozilla-firefox/firefox@58fed86b1b6864ad71b83c910a879d6f1a6b678b`.
The following facts were checked against that exact source revision, then
compared with the current lifecycle generator:

- `audiounit_stream_init()` holds the Context mutex, creates the stream,
  takes the stream mutex, and calls `audiounit_setup_stream()` before
  publishing the stream to its caller.
- `audiounit_stream_start()` takes the Context mutex, clears shutdown/drain
  state, and calls `audiounit_stream_start_internal()`.
- The current generator places `cubeb_ios_acquire_audio_session()` in
  `audiounit_stream_start_internal()`, immediately before the AudioUnit
  start calls. The AudioUnit setup and resampler construction therefore
  precede that acquisition.
- `audiounit_reinit_stream()` takes the Context mutex, stops the stream,
  takes the stream mutex, closes and rebuilds that one stream, and restarts
  it if it was previously running. It is not a Context-wide rebuild.
- The process-wide AVAudioSession listener is intentionally keyed by stream
  identity. Multiple streams in one Context queue their callbacks on the
  same serial queue, while streams in different Contexts can rebuild on
  different queues. This is necessary fan-out, not evidence that the listener
  should be collapsed to one entry per Context.

### Implementation consequence

The next runtime change must preserve the established lock order
(Context mutex, then stream mutex) and must account for both entry paths:
initial stream start and route-change restart. A start-time policy transition
must not allow a stream to start with AudioUnit formats or resamplers built
against an earlier route generation. Any solution must also cover other
already-running streams whose hardware format becomes invalid, not merely
refresh the candidate stream.

A naïve call to `audiounit_reinit_stream()` from inside
`audiounit_stream_start_internal()` is not safe: the normal start path and
the reinit path have different stream-mutex ownership, and reinit itself calls
`audiounit_stream_start_internal()`. The transaction design must therefore
be integrated at a caller boundary or use an explicit lock/ownership-aware
helper; it must not recurse through the existing start path.

No runtime behavior was changed by this source confirmation. No validator,
compiler, TIPA build, or physical-device test was run.


## 2026-12-11 implementation step: serialize control-path AudioUnit transactions

The lifecycle generator now introduces a process-wide
`std::recursive_mutex` in the iOS Cubeb helper translation unit and exports
C-linkage begin/end functions for it. The generated C++ adds a non-copyable
RAII guard and acquires it on the following control paths:

- outer stream start, after acquiring that stream's Context mutex and before
  session activation/route comparison/AudioUnit start;
- lock-taking single-stream reinitialization, after acquiring the owning
  Context mutex;
- per-stream route/interruption/reset rebuild, after explicitly acquiring the
  owning Context mutex and before moving its active lease into the
  reconfiguring registry;
- AudioUnit stop, after its caller has acquired the owning Context mutex, so
  stop and session-lease release cannot interleave with another Context's
  start/rebuild transaction.

The required lock order is now **Context mutex -> process-wide AudioUnit
transaction mutex -> AVAudioSession helper synchronization**. The coordinator
mutex is recursive because the outer start transaction can invoke the
lock-aware reinitialization helper while it already owns the transaction.
The lock is not used by real-time render callbacks, and no coordinator task
waits synchronously for another Context queue.

This is deliberately a first serialization layer, not the complete
process-wide state machine in this design document. It prevents concurrent
control-path AudioUnit construction/rebuild/stop transactions from different
Contexts, but it does not yet perform one atomic fan-out/rebuild/commit across
all affected streams when aggregate category or route policy changes. A
follow-up must add transaction-wide affected-stream discovery and completion
aggregation without violating the lock order or queue-drain lifetime rules.

The static validator now asserts the lock implementation, lock order, and
coverage of start, reinit, route rebuild, and stop. The generator, validator,
and helper patch were re-read from GitHub after editing. No validator, compiler,
CI, TIPA packaging, or physical-device test was run.


The same recursive guard also covers the internal AudioUnit start path and
final stream destruction, so context-wide recovery and destroy-time lease
release cannot bypass the transaction merely because they do not enter through
the public outer-start/reinit wrappers. The route callback explicitly acquires
the Context mutex before the coordinator guard and only then moves its lease
into the reconfiguring registry.


A queued per-stream route callback now rechecks `destroy_pending` after it
has acquired the Context mutex and the process-wide transaction guard. This
covers the case where destruction begins while the callback is blocked waiting
for that Context mutex; the callback clears its pending flag and exits without
restarting a stream that is already entering teardown.


## Follow-up: cover first-time AudioUnit construction

A call-graph recheck found that route rebuild, start, stop and destroy were
covered by the process-wide guard, but first-time stream initialization still
constructed its AudioUnit while holding only the owning Context mutex. That
left a cross-Context overlap window before a stream was ever started.

The generator now inserts the same guard immediately after
`auto_lock context_lock(context->mutex)` in `audiounit_stream_init`. This
covers initial `audiounit_setup_stream` and the stream's first AudioUnit
construction while preserving the established Context-before-coordinator
lock order. The validator asserts both locks and their order in this path.

The guard is deliberately not inserted inside `audiounit_setup_stream`
itself: setup can be called with a stream mutex already held during
reconfiguration, and acquiring the process-wide mutex there could invert the
global-before-stream order used by start/rebuild paths. The safe boundary is
the higher-level init transaction, before stream-level setup locks are taken.


## Follow-up: publish stream teardown before stopping

The upstream destruction path previously stopped the AudioUnit first and only
then set `destroy_pending`. Between those operations, a route/interruption
notification could still enqueue a rebuild for a stream whose destruction had
already begun.

The generator now publishes `destroy_pending = true` before the optional
stop operation. Already-running callbacks are still serialized by the owning
Context mutex and process-wide AudioUnit transaction guard; callbacks that
have not begun observe the flag and exit. Listener removal then prevents new
fan-out, and the existing synchronous Context-queue barrier drains work that
was dispatched before removal before `audiounit_stream_destroy_internal`
releases the stream.

The validator checks the required order:
`destroy_pending` -> stop -> listener removal -> serial-queue drain.
This change narrows the teardown race without holding the process-wide
transaction mutex while synchronously waiting on another queue.


## Follow-up: defer route rebuilds for stopped streams

Route notifications are process-wide, but rebuilding an AudioUnit for every
registered stream is unnecessary when a stream is already stopped. The iOS
route callback now checks `shutdown` under the owning Context mutex and the
process-wide AudioUnit transaction guard. If the stream is stopped, it clears
the callback's pending flag and leaves the route candidate uncommitted.

That is deliberate: the next stream start rechecks the current route
generation before starting the AudioUnit. Thus inactive streams avoid
unnecessary teardown/recreation during device changes, while active streams
still take the serialized rebuild path. The validator now checks that the
stopped-stream guard occurs before the rebuild call.

This is a control-path/resource optimization; no RAM, CPU, thermal, or battery
improvement is claimed without runtime measurements.


## Follow-up: preserve route recovery state after bounded retries

The route-commit helper previously cleared its owned pending candidate even
when its three immediate retries had been exhausted. If no further route
notification arrived, that erased the only record that the listener had not
committed the observed process generation.

The helper now clears an owned candidate only after a successful commit or
when it is scheduling another bounded retry. On retry exhaustion it retains
the pending configuration and generation. This does not claim that an active
AudioUnit has been rebuilt; it preserves explicit recovery state so a later
start or route reconciliation can detect and reconcile the generation rather
than treating the listener as fully caught up. Immediate retry work remains
bounded to three dispatches, with no unbounded queue loop.


## Follow-up: scope stale-commit retry budgets to route generations

The retry counter is now paired with the process configuration generation.
A late completion from an older route epoch cannot consume the retry allowance
for a newer epoch, and a new notification resets the counter against the exact
generation observed before cross-Context fan-out. The retry loop remains
bounded; the retained pending candidate behavior after exhaustion is unchanged.


## Follow-up: one-shot delayed recovery after retry exhaustion

Three immediate stale-commit retries remain the fast path. If all three are
exhausted, the listener now schedules at most one delayed recovery callback
for that exact process generation. The delayed callback runs on the owning
Context queue after a short settling interval, then rechecks under the
AVAudioSession registry lock that the listener is still registered and still
owns the same pending generation before invoking its route callback.

A newer route notification invalidates the delayed token, and a successful
commit clears it. Listener removal also makes the delayed callback a no-op;
the block does not dereference the stream pointer unless the registry still
contains its listener entry. This provides one bounded recovery opportunity
for a transient cross-Context race without creating a periodic retry loop or
an unbounded queue backlog.

This is source-level recovery logic only. It does not establish successful
AudioUnit reconstruction under real route churn; that still requires the
deferred lifecycle validation and device testing.


## Follow-up: unregister listeners before Context queue teardown

Stream destruction now has a concrete process-wide listener removal operation.
It removes the stream key under the AVAudioSession registry synchronization
domain and releases the listener's retained committed/pending configuration
and input/output device snapshots. It deliberately does not synchronously
wait on the Context queue while holding the registry lock.

The destroy path first publishes `destroy_pending`, unregisters the listener,
and then drains the owning serial queue before freeing the stream. Delayed
route-recovery blocks re-check registry membership on that same queue; if
unregistration wins, they become no-ops. If a recovery callback has already
started on the queue, the destroy drain waits for it to finish before stream
storage is released.

This closes the registry-entry and retained-snapshot teardown gap at source
level. Queue-drain ordering and concurrent route churn still require the
deferred lifecycle validation and runtime testing.


## Follow-up: make lease restoration failure observable

The end-of-reconfiguration helper now returns a success result instead of
silently discarding the aggregate AVAudioSession policy update result. After
the stream's prior lease is restored (or discarded after a failed rebuild),
the helper recomputes the process-wide category/mode/channel policy. If that
policy update fails, a just-restored lease is removed, surviving owners get a
best-effort policy recomputation, and the route callback converts an otherwise
successful AudioUnit rebuild into a stream error notification.

This avoids reporting a route rebuild as successful while the shared
AVAudioSession policy could not be restored. It does not guarantee recovery
from an AVAudioSession API failure; it makes the failure visible and avoids
retaining a false healthy lease. Static validation and runtime fault injection
remain pending.


## Follow-up: reject duplicate listener identities

Listener registration now checks the process-wide registry under the same AVAudioSession synchronization lock before inserting. A duplicate Context identity is rejected instead of overwriting the existing map entry. This prevents silently replacing its queue/callback set and orphaning the retained route/device snapshots owned by the previous registration. Normal teardown continues to remove the exact identity and release those snapshots before the Context serial-queue drain. The static validator now asserts that registration uses emplace and rejects duplicates rather than using operator[].


## Follow-up: enforce one lease state per stream during route rebuild

The per-stream reconfiguration begin helper now rejects a second begin while
the same stream identity already has a pending reconfiguration lease. It uses
a checked map insertion and removes the active entry only after insertion
succeeds. This prevents accidental replacement of the original pending
requirements and makes the active-to-reconfiguring transfer explicit and
failure-safe. The static validator checks duplicate rejection and insertion
ordering.

The acquire path also reports a failed best-effort policy restoration when
candidate configuration fails after a partial AVAudioSession mutation. The
failure remains observable in logs rather than being silently discarded.

These are registry consistency and diagnostics safeguards. They do not
replace the still-required cross-Context transaction coordinator, fault
injection, build validation, or physical-device testing.

The ordinary AudioUnit start routine is also used by the route-rebuild path.
During that restart, the stream's original lease is intentionally held in
`sReconfiguringStreams`; attempting a fresh acquisition would otherwise add
the same stream to `sActiveStreams` as well. Acquisition now recognizes this
pending identity, reapplies the aggregate policy and reactivates the session
without inserting a second lease. The route callback remains responsible for
moving the pending lease back to active only after the rebuild completes.

The route callback now treats a failed active-to-pending lease transfer as a
hard precondition failure. It does not run AudioUnit teardown/rebuild when the
stream cannot prove ownership of its process-wide Session requirements. The
stream follows the existing error-notification path instead. This closes the
previous gap where a failed `begin` could be followed by an unprotected
rebuild, allowing another Context's category/route update to race it.

Lease restoration at the end of a rebuild now uses checked `emplace`
rather than map indexing. If an active entry already exists for that stream,
the helper keeps the active lease authoritative, rejects the duplicate
restoration, retires the redundant pending snapshot, and recomputes the
aggregate process policy. It reports failure even if that best-effort policy
reapplication succeeds, so the route callback does not report the rebuild as
healthy after an ownership invariant violation.

## Follow-up: transactional Session acquisition rollback

A new stream acquisition now checks interruption and media-services-reset state before changing the process-wide category. It captures AVAudioSession activation errors and commits the stream lease only after activation succeeds. If candidate policy configuration partially succeeds but a later configuration step fails, or if setActive:YES fails, the helper recomputes the aggregate policy using only already-owned active/reconfiguring streams. This prevents a failed new stream from leaving its recording/category requirements applied to other streams without owning a lease. Rollback is best-effort: an AVAudioSession API failure may still prevent restoration, and fault-injection/runtime validation remains pending.

## Follow-up: retain and retry failed final-owner deactivation

Final-owner release and route-rebuild completion now share a checked
`cubeb_ios_deactivate_audio_session_if_unowned_locked` helper. It refuses to
deactivate while either active or reconfiguring stream leases remain, records
a failed `setActive:NO` as
`sAudioSessionDeactivationPending`, and logs the failure rather than treating
an empty registry as proof that the OS session is inactive.

A later release retries the pending deactivation even if that stream identity
no longer has a lease. Idle interruption/media-services recovery also retries
instead of reactivating an ownerless session. A successful activation by a
new or restarting owner clears the pending marker because the process session
is once again intentionally active. The static validator checks the shared
guard, pending-state transitions, and retry call sites. This is source-level
protection only; AVAudioSession failure injection and device behavior remain
unverified.


## Follow-up: apply preferred output channels only after activation

The output-channel policy is now separated from category/mode configuration.
Apple documents that `setPreferredOutputNumberOfChannels:error:` must run
after the category and mode are set and the session is active; values below
one are rejected. The previous combined helper attempted to set this
process-wide preference before the new stream activated the session.

The generator now:
- computes the process-wide maximum channel requirement separately from
  category/mode aggregation;
- applies the channel request only after `setActive:YES` succeeds, and before
  committing a new stream lease;
- reapplies the surviving aggregate after release and route-rebuild completion;
- reapplies the aggregate after interruption/media-services resume;
- on a failed post-activation candidate channel request, restores surviving
  owners' category/channel policy, or deactivates the session if the candidate
  was the only would-be owner;
- when no stream requests a specific channel count, uses the current route's
  actual `outputNumberOfChannels` as the best supported replacement for a
  stale explicit preference. It does not pass zero to an API that rejects
  channel counts below one.

This is a best-effort reset to the current route's actual channel count, not
a claim that AVAudioSession exposes an API to clear the preferred-channel
property back to its original unspecified state. The policy remains process
wide, and route changes can alter the available maximum/actual channel count.
The static validator has corresponding ordering and rollback assertions.
No validator, compiler, CI, TIPA build, or physical-device test was run.


## Follow-up: make duplicate stream acquisition idempotent

The public outer-start transaction acquires and configures a stream lease
before comparing the route snapshot. It then enters the internal AudioUnit
start path under the same process-wide recursive transaction guard. That
nested path previously found the already-active lease and repeated the
process-wide category and preferred-output-channel configuration calls.

The existing-owner branch now returns success without repeating those
setters. The lease already contains the requirements used by the outer
transaction, and no competing Context control transaction can change the
aggregate policy while the recursive transaction guard is held. This removes
redundant AVAudioSession work and avoids introducing a second setter failure
point during the same stream start. The pending-reconfiguration branch still
reactivates the session and reapplies the aggregate channel policy because it
represents a genuine route-rebuild restart, not a duplicate acquisition.

The static validator now checks that the existing-owner branch is a no-op
while the pending-owner path continues to reapply channel policy. No
validator, compiler, CI, TIPA build, or physical-device test was run.


## Follow-up: fan out locally initiated process-wide Session changes

A cross-Context audit found that the process configuration generation was
advanced by system route notifications and observed by a stream when it
started, but a category/mode/output-channel change initiated by that start
did not itself notify other registered stream listeners. Such a policy change
does not guarantee a separate route-change notification. Consequently, an
already-running AudioUnit in another Context could continue using a setup
snapshot from the prior process-wide AVAudioSession configuration.

When `cubeb_ios_update_audio_route` observes a new process generation, it now
asynchronously fans that generation out to every other registered stream
listener. The initiating stream is excluded because its caller owns the
current rebuild. The fan-out resets each listener's stale-commit retry and
delayed-recovery tokens for the new generation, then dispatches its existing
route callback on the listener's owning serial queue. The callback re-reads
the current process configuration and follows the normal lease-preserving
AudioUnit rebuild and generation-checked commit path.

The fan-out is asynchronous and does not wait on another Context queue while
holding the AVAudioSession registry lock. A stream that is stopped still
takes the existing stopped-stream fast path and reconciles the pending
generation on its next start. Listener removal remains safe because the
callback rechecks listener registration before touching stream state, and
the destroy path drains the owning queue before freeing the stream.

The static validator now checks that local process-generation changes are
fanned out to other listeners and that retry state is reset for the new epoch.
This closes the missing notification path at source level; concurrent route
churn, queue teardown races, AudioUnit rebuild success, and real background
audio coexistence still require runtime validation. No validator, compiler,
CI, TIPA build, or physical-device test was run.


## Follow-up: do not uninitialize a voice-processing unit after stop failure

A start rollback audit found a resource-lifecycle hazard in the output-start
failure path. If the input AudioUnit had already started and
`AudioOutputUnitStop` failed, the old rollback continued to call
`AudioUnitUninitialize` on that potentially running unit. That can invalidate
a render path that the OS may still be executing.

The generated rollback now records whether the input unit was actually
stopped. Voice-processing uninitialization occurs only after a successful
stop (or when there was no input unit to stop). If stop fails, the initialized
state is retained and a diagnostic is emitted so the normal stop/destroy
lifecycle can retry cleanup without falsely claiming the unit was uninitialized.
The validator now asserts this ordering and guard.

This is a failure-path safety improvement, not a claim that the unit will
always stop successfully. A stop failure still requires runtime fault
injection and device-level confirmation. No validator, compiler, CI, TIPA
build, or physical-device test was run.


## Follow-up: preserve the Session lease when AudioUnit stop fails

The upstream stop routine asserted that `AudioOutputUnitStop` succeeded, but
in release builds the assertion does not provide error handling. The
process-wide lease release added around that routine could therefore
deactivate or reconfigure AVAudioSession even if an input or output AudioUnit
had failed to stop and might still be executing.

The generated iOS path now:
- records input and output stop failures in a per-stream atomic state;
- keeps the stream's process-wide Session lease while either stop fails;
- returns `CUBEB_ERROR` from the public stop operation before reporting
  `CUBEB_STATE_STOPPED`;
- refuses a new start while the previous stop failure remains unresolved;
- lets a subsequent stop attempt retry both AudioUnit stops, clearing the
  failure state only when the new attempt succeeds;
- preserves the voice-processing AudioUnit initialization after a failed
  input stop during start rollback, and does not release its lease.

Non-iOS stop behavior retains the upstream assertion path. The validator now
checks both stop results, lease retention, error propagation, and the restart
guard. A stop failure can still require teardown-level recovery; destroy-time
handling and injected AudioUnit failures remain part of the outstanding
lifecycle audit. No validator, compiler, CI, TIPA build, or physical-device
test was run.


## Follow-up: retry a failed AudioUnit stop during final destruction

The public stop path can now return an error while leaving the stream's
`shutdown` flag set. The upstream destroy wrapper skips its ordinary stop
call when that flag is already set, so without an additional step destruction
would proceed directly to closing the units.

The generated iOS `audiounit_stream_destroy_internal` now detects the
per-stream stop-failure state and retries `audiounit_stream_stop_internal`
under the process-wide transaction guard before closing the stream. If the
retry still fails, it records that condition, then continues to the existing
close path. The process-wide Session lease is released only after
`audiounit_close_stream` has uninitialized/disposed the input and output
AudioUnits and cleared their pointers.

This is a bounded teardown fallback: a persistent OS stop failure is not
treated as success, but final destruction still disposes the owned units
before relinquishing Session policy. The validator now checks retry-before-
close-before-release ordering. AudioComponent disposal error handling,
failure injection, and runtime confirmation remain outstanding. No validator,
compiler, CI, TIPA build, or device test was run.


## Follow-up: route-rebuild failure must honor stop-failure ownership

A second release site exists in the Context route-rebuild failure path. After
a failed AudioUnit restart, it stops the stream and previously released its
Session lease unconditionally. If that stop itself fails, this would bypass
the per-stream stop-failure protection used by normal stop and rollback.

The route-rebuild failure path now releases the lease only when the stop
attempt succeeded. If the AudioUnit remains potentially active, it keeps the
lease and logs the condition; final stream destruction performs the bounded
stop retry and closes the units before releasing ownership. The validator
checks this route-specific failure branch as well.


## Follow-up: close aliased AudioUnits only once

The upstream close routine independently uninitialized and disposed
`input_unit` and `output_unit`. Elsewhere in the same backend, start logic
explicitly checks whether those handles are identical, so the close path must
not assume they are always distinct. If a duplex configuration shares one
AudioUnit pointer, the previous close sequence could dispose the same
AudioComponentInstance twice.

The generated close routine now snapshots both handles, closes the input
instance, and closes the output instance only when it is non-null and distinct
from the input handle. Both stored pointers are cleared after the cleanup
attempts. It also records non-success results from each
`AudioUnitUninitialize` and `AudioComponentInstanceDispose` call instead of
silently discarding them. The validator checks the alias guard and all four
error-reporting paths.

This does not claim that a failed CoreAudio dispose can be recovered after
the owning stream is destroyed; it makes such failures observable and avoids
a duplicate dispose. Runtime fault injection and device validation remain
outstanding. No validator, compiler, CI, TIPA build, or physical-device test
was run.


The same alias case also applies to stop: the upstream internal stop routine
could call `AudioOutputUnitStop` on both fields even when they reference the
same AudioUnit. The iOS stop path now skips the output stop when it aliases
the input handle, preventing duplicate stop operations and avoiding a
spurious failure state from a second stop on an already-stopped instance.
