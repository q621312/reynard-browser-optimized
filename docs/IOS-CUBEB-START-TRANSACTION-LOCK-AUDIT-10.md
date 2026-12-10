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

The current source has no lock-aware reinit entry point and no setup-generation
field. Moving the existing acquisition call earlier alone does not repair the
format mismatch; calling the existing reinit helper from the inner start
helper risks recursive Context locking. Adding a process-wide mutex around the
whole start/reinit sequence risks lock inversion between Context queues.

Therefore this change deliberately records the verified constraints rather
than introducing an unproven lock or a redundant AudioUnit rebuild. The next
code change must first refactor reinitialization into a lock-aware internal
routine and add a setup-time route-generation snapshot; only then can start
perform an acquire/compare/rebuild/start transaction safely.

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
