# iOS Cubeb Real-Time Callback and Mix-Path Audit 06

Date: 2026-12-10

## Scope

This audit examines the iOS-specific AudioUnit callback changes in the pinned
Reynard 0.24.3 cubeb patch series. It distinguishes browser audio glitches
from the separate question of whether Gecko background CPU work can starve
another app's music playback.

## Confirmed callback behavior

### Voice-processing output mixer

The iOS patch adds `audiounit_voice_output_callback()`. It:

1. Renders the voice stream's own output, or writes silence when the voice
   stream has no output side.
2. Attempts to acquire `context->output_mutex` using
   `std::try_to_lock`.
3. If the lock is unavailable, returns immediately without rendering/mixing
   the other entries in `context->output_streams` for that callback.
4. Otherwise, calls `AudioUnitRender()` once for each registered output
   converter and sums the samples into the voice output buffer.

The non-blocking lock is preferable to waiting on a normal mutex from a
real-time audio callback. However, lock contention means secondary browser
output streams can be omitted for that callback. This is a potential
in-browser audio discontinuity when the voice-processing shared-output path
is active; it is not evidence that an external music app is directly muted.

The per-callback work also scales with the number of output streams and the
number of frames/channels. It must be measured before changing the mixing
architecture.

### Error and reconfiguration handling

The patch adds `audiounit_stop_and_notify_from_callback()` so the callback
does not call `AudioOutputUnitStop()` on its own I/O thread. It atomically
marks shutdown and dispatches stop/state-notification work to the context's
serial queue after the callback returns.

The buffer-size recovery path updates an atomic minimum-frame requirement and
requests asynchronous reconfiguration. This avoids waiting for the
reconfiguration transaction inside the real-time callback, but a callback
that detects an undersized buffer deliberately emits silence for that cycle.

### Logging overhead

The iOS patch changes the verbose/normal audio logging macros so they check
the configured log level and callback before scheduling asynchronous log work.
This avoids dispatching log blocks when the corresponding log level is
disabled. Preserve this optimization; do not add per-callback logging.

## What this does not prove

- The patch does not explicitly assign a custom QoS or thread priority to the
  AudioUnit real-time callback. The callback's scheduling is managed by the
  audio subsystem; background Gecko tasks must not be promoted in a way that
  competes unnecessarily with real-time audio.
- The callback mixer is not the same process as an external music app. Its
  lock contention can explain browser-side mix gaps, but cannot alone explain
  why another app's audio stutters when Reynard enters the background.
- No source-only inspection can prove the reported external-app stutter is
  fixed. It needs device-level playback and scheduling measurements.

## Required measurements

On iOS 15 and iOS 16 devices, collect low-overhead counters (not per-callback
logs) for:

- AudioUnit callback duration and deadline/underrun indicators;
- voice-mixer lock-contention count;
- number of active output converters and frames/channels mixed;
- buffer-too-small and asynchronous reconfiguration counts;
- stream start/stop and route/interruption transitions;
- foreground/background state and browser process scheduling tier;
- CPU usage of Gecko parent/content processes while an external music app
  plays.

Run the matrix with: external music alone; Reynard foreground with silent
video; Reynard foreground with audible live video; Reynard background with
audible live video; voice/capture active; and route changes. Compare external
music continuity separately from browser audio continuity.

## Engineering direction

Do not lower the priority of the AudioUnit callback to save power. Reduce
non-real-time Gecko work, background timers, redundant flushes, and avoidable
decode/render work instead. Keep callback code bounded, allocation-free, and
non-blocking. Any mixer change must preserve callback safety and be benchmarked
for both latency and CPU cost.

No runtime source behavior was changed by this audit. No compilation, TIPA
packaging, or physical-device performance test was performed.
