# iOS cubeb start-time route transaction: lock-boundary audit

## Scope

This note records the exact pinned Gecko call graph relevant to the unresolved
startup-format race. It is an implementation constraint, not a claim that the
race has been fixed.

Pinned upstream source: `mozilla-firefox/firefox@58fed86b1b6864ad71b83c910a879d6f1a6b678b`,
`media/libcubeb/src/cubeb_audiounit.cpp`.

## Confirmed lock and setup order

- `audiounit_stream_init` takes the Context mutex, creates the stream, takes
  the stream mutex, and calls `audiounit_setup_stream` before publishing it.
- `audiounit_stream_start` takes the Context mutex, clears shutdown/drain
  state, and calls `audiounit_stream_start_internal`.
- The current overlay acquires/activates AVAudioSession inside
  `audiounit_stream_start_internal`, immediately before
  `AudioOutputUnitStart`. The AudioUnit format, converter and resampler have
  already been established by setup.
- `audiounit_reinit_stream` independently takes the Context mutex, stops the
  running stream, then takes the stream mutex, closes/recreates the AudioUnit
  and calls setup. It restarts through `audiounit_stream_start_internal`.
- Consequently, calling `audiounit_reinit_stream` from the existing
  `audiounit_stream_start_internal` acquisition path would recursively enter
  the Context mutex and then the start path. It is not a safe repair.
- The stream mutex is acquired only after the Context mutex in the reinit path.
  Any replacement must preserve this order.

## Required transaction shape

A correct fix needs an explicit start transaction at the outer start boundary,
not an implicit reinit from the inner AudioUnit-start helper:

1. Acquire/configure the process-wide AVAudioSession before deciding whether
   the existing AudioUnit configuration is reusable.
2. Compare a stable route/configuration generation captured when the AudioUnit
   was last set up against the now-active session configuration. The snapshot
   must include category, mode, category options, preferred input/output
   constraints, actual route UIDs, sample rate, and channel counts.
3. If the generation differs, rebuild the stream while the caller owns the
   Context mutex, using a lock-aware internal reconfiguration routine that does
   not reacquire that mutex. It must acquire the stream mutex only after the
   Context mutex, as the current reinit routine does.
4. The same transaction must be used by normal start and route-change restart.
   A rebuild must not release the process-wide session lease between stopping
   and restarting the stream.
5. A failed setup/start must roll back the candidate lease and any partially
   started input/output AudioUnits. A successful start commits the lease.
6. Cross-Context work must not hold a global coordinator lock while waiting for
   another Context queue or while executing real-time callbacks. Session
   mutation is serialized, but AudioUnit rebuilds remain owned by their
   respective Context queues.

## Why no speculative lock patch was applied

At the time of this original audit, the source had no lock-aware reinit entry
point and no start-time route comparison. The implementation below now adds
the lock-aware helper and uses the existing per-stream AVAudioSession listener
snapshot to detect configuration changes after session activation. A process-
wide lock around the entire cross-Context rebuild sequence is still avoided,
because it could create lock inversion between Context queues.

## Verification status

- Pinned upstream source inspected directly.
- Lock order and call relationships statically confirmed from that revision.
- No runtime test, iOS build, CI validation, or device benchmark performed.

## Implemented prerequisite: lock-aware reinit split

The source generator now splits the original reinitialization function into:

- `audiounit_reinit_stream_locked`, which contains the original stop/close/setup/
  restart body and assumes the caller already owns the Context mutex.
- `audiounit_reinit_stream`, which preserves the original external contract by
  acquiring the Context mutex and delegating to the locked helper.

The callback-facing wrapper has an explicit forward declaration because its
call site precedes the function definition. The lifecycle validator now checks
that the internal helper does not reacquire the Context mutex and that the
wrapper still does.

This is a behavior-preserving prerequisite only. No start-time acquire/compare/
rebuild transaction is wired yet, and no setup-generation snapshot exists yet.
The transformation has not been executed against the full pinned Gecko tree;
the validator, build, CI, and device tests have not been run.


## Implemented: outer-start acquire/compare/rebuild transaction

The generator now modifies `audiounit_stream_start` (the Context-lock-owning
outer boundary), rather than trying to reinitialize from
`audiounit_stream_start_internal`:

1. It acquires the stream's process-wide AVAudioSession lease first.
2. It compares the current process-wide session/route snapshot with the
   per-stream snapshot captured when the listener was registered after
   AudioUnit setup.
3. If activation changed the effective configuration, it calls
   `audiounit_reinit_stream_locked` while the Context mutex is already held.
   The stream remains marked shutdown during this rebuild, so the helper does
   not stop or restart AudioUnits that have not started yet.
4. It then clears shutdown and enters the existing inner start helper. The
   latter's acquire is idempotent for the same stream identity.
5. If the rebuild fails, the stream lease is released. If AudioUnit start fails,
   the existing inner rollback releases the lease and the outer function
   restores the shutdown state.

The validator now checks the outer transaction's operation ordering and
forbids calling the lock-aware reinit helper from the inner start helper.

This closes the specific first-start race where AVAudioSession activation
changes the route or hardware format after AudioUnit setup. It does **not**
yet provide a global serialization protocol for simultaneous AudioUnit
rebuilds across independent Context queues, nor does it prove zero audio gaps
on real hardware. The transformation has not been run against the complete
Gecko source tree; no validator, build, CI, or device test has been run.


## Reference-driven correction: acknowledge route only after rebuild success

The prior route comparison also mutated the saved snapshot before AudioUnit
reconstruction. If reconstruction failed, the next start or route notification
could treat the failed target as already acknowledged and skip the needed
rebuild. The contract is now split: comparison is non-mutating, and
`cubeb_ios_commit_audio_route` records the new snapshot only after successful
AudioUnit reconstruction. Both the outer first-start path and queued rebuild
path commit only on success, leaving failures retryable.

This is a source-level retry-safety correction, not a claim of measured
zero-gap playback. No validator, compile, CI, or device test was run.


The pending route candidate is also checked at commit time: if another Context
changes the process-wide AVAudioSession configuration while a stream rebuilds,
that stream does not acknowledge the newer configuration against an AudioUnit
built for the older candidate. Its prior committed snapshot remains, so a later
route callback/start can detect the mismatch again.


## Per-stream lease preservation during route rebuild

A lifecycle review found that a single-stream route/interruption rebuild moved
its active session lease into the reconfiguring registry, then called
`audiounit_reinit_stream`. The stop path only checked the Context-wide
`reconfiguring` flag, which is not set for a single-stream callback. It could
therefore release the pending lease during the rebuild.

The generator now adds an iOS-only atomic
`cubeb_stream::ios_session_reconfiguring` flag, brackets the per-stream
rebuild with it, and makes every stop release path preserve the session lease
when either the Context-wide or per-stream rebuild flag is active. This keeps
single-stream and whole-Context rebuild ownership distinct without introducing
a global lock across Context queues.

This is source-generator work only; the transformation has not been applied to
a complete Gecko checkout and has not been validated or compiled.


## Cross-Context route epoch and ABA protection

A further race review found that comparing only the current configuration array
is insufficient: the process-wide route can transition A -> B -> A while one
Context is rebuilding. At commit time the current array may again equal A,
even though the AudioUnit rebuild overlapped a different hardware epoch.

The generator now adds a monotonically increasing process-wide audio
configuration generation, records it on each stream listener, advances it
inside the route-notification fanout before callbacks are dispatched to
independent Context queues, and stores the generation alongside each pending
route candidate. A Context may commit its snapshot only when both the
configuration array and the generation still match. This is nonblocking:
each AudioUnit rebuild remains owned by its own Context queue, and no global
lock is held while waiting for another queue.

This closes the specific ABA acknowledgement hole at source level. It does
not serialize simultaneous AudioUnit rebuilds, guarantee gapless playback,
or replace a real iOS route-change stress test. The generator has not been
applied to a complete Gecko checkout; no validator, build, CI, or device test
has been run.


## Restore session ownership after a successful single-stream rebuild

A follow-up lifecycle review found that the per-stream rebuild guard preserved a
lease during audiounit_stream_stop_internal, but the completion helper then
unconditionally erased the pending lease. Since route/interruption rebuilds
restart through the internal AudioUnit path, they do not pass through the outer
normal-start lease acquisition. A successfully restarted stream could
therefore remain audible while disappearing from the process-wide ownership
registry.

The generator now passes the rebuild result to
cubeb_ios_end_audio_session_reconfiguration. On success, the helper moves
the original requirements from the pending registry back into the active
registry; on failure, it discards the failed stream's lease. It only deactivates
AVAudioSession when both registries are empty. The validator now checks both
the success transfer and the callback's success/failure handoff.

This is a source-level correction. The validator has intentionally not been
run yet, and the generator has not been applied to a complete Gecko checkout;
there is no compile, CI, or device-test result for this change.


## Retry a stale cross-Context route commit on its owning queue

A route rebuild can become stale even when no fresh route-change notification is
delivered: another Context may activate the process-wide session or change its
category while this Context is rebuilding. Rejecting the stale candidate is
necessary, but merely clearing the pending candidate can leave the stream on
an old AudioUnit configuration until some unrelated future event.

The commit helper now detects a rejected candidate and schedules the listener's
existing route callback asynchronously on that listener's own serial queue.
The callback re-reads the latest process-wide configuration and performs the
normal guarded rebuild path. The session lock is released before the queued
callback runs; there is no cross-Context wait and no AudioUnit operation inside
the AVAudioSession synchronization region. The existing destroy sequence
removes the listener and drains its serial queue, while the callback's
destroy-pending guard prevents work on a stream being torn down.

This is a source-generator change and a validator assertion. It has not been
applied to a complete Gecko checkout, compiled, run through CI, or tested on
hardware. Continuous configuration churn can cause repeated rebuild attempts;
the runtime stress test must verify bounded recovery and absence of queue
starvation.


## Bound immediate retries under continuous session churn

The first stale-commit recovery implementation could repeatedly enqueue route
rebuilds if another Context kept changing the shared AVAudioSession while a
stream was being rebuilt. This follow-up adds a per-listener retry budget of
three immediate retries. A successful commit or a fresh route notification
resets the budget. This prevents an unbounded self-enqueue loop from
monopolizing the owning Context queue.

When the budget is exhausted, the listener stops immediate retries and relies
on a subsequent route notification or normal outer-start configuration check
to trigger another reconciliation. This is a deliberate safety bound, not a
claim that every continuous-churn scenario recovers without another event.
The runtime stress test must still verify convergence, retry frequency, and
queue fairness under concurrent route changes.

The generator, validator assertions, and this audit note are source changes
only; no validator, compiler, CI, TIPA build, or device test has been run.
