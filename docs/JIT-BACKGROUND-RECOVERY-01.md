# JIT Background Recovery Audit 01

## Scope

This change targets the JIT attach/watchdog path for the pinned Reynard 0.24.3 source baseline. It does not disable JIT, alter Gecko scheduling, stop media, or kill content processes on iOS 16.

## Findings

- The JIT attach operation runs synchronously on a serial `attachQueue`.
- A separate `watchdogQueue` fires the preflight timeout after five seconds.
- The watchdog and attach completion can race. A watchdog can report failure while the synchronous attach is still running; the attach may then return and report success after the failure has already been handled.
- The failure UI is deferred while the application is inactive and presented on the next `didBecomeActive`. Therefore, an alert appearing immediately after foregrounding does not prove the failure originated at that instant.
- On iOS 16.2, the TXM path guarded by iOS 26 availability is not active. The TrollStore/no-sandbox route uses the bundled ptrace helper through `spawnRoot`.

## Targeted mitigation

1. Increase the preflight watchdog from 5 to 15 seconds to tolerate transient scheduling/helper delays. This is a conservative mitigation, not a proven root-cause fix.
2. Associate each pending attach with a UUID token protected by a dedicated serial state queue.
3. Let exactly one side win the completion race: either attach completion consumes the token, or the watchdog consumes it. A late attach result cannot send a contradictory second status or trigger a second failure path.
4. Log PID, elapsed attach time, timeout, and NSError domain/code. No page URLs, browsing data, or user content are logged.

## Important limitations

- The serial attach queue still means a slow attach can delay later child-process attach jobs. This patch intentionally does not redesign JIT attachment concurrency because the underlying helper and Gecko lifecycle contract need more evidence first.
- A real attach failure still triggers the existing failure/JIT-less handling.
- The 15-second threshold may delay detection of a genuinely stalled attach.
- The patch has not been compiled or tested on device. It must pass clean application against the pinned upstream commit, CI build, and iPhone 12 mini/iOS 16.2 background-resume testing before being considered validated.

## Device test matrix

- Keep JIT enabled and keep the same TrollStore signing/entitlements.
- Open several tabs, including a page with active media, then background the browser for 10 minutes and resume.
- Repeat with 30 minutes and overnight background intervals.
- Confirm the browser resumes without an immediate JIT failure screen.
- If a failure occurs, capture the `[JIT]` log lines and the displayed error code.
- Confirm media playback, background audio, PiP, tab restoration, and normal browsing still work.
