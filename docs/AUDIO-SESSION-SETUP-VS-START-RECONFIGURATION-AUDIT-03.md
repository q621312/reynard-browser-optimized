# Audio Session Setup Versus Start Reconfiguration Audit 03

Date: 2026-12-10

## Finding

The guarded lifecycle transformation separates session activation from stream setup, but it does not defer all process-wide session mutation until stream start.

In `tools/apply-audio-session-lifecycle.py`:
- `audiounit_setup_stream()` is changed to call `cubeb_ios_configure_audio_session(stm, ...)`;
- that helper builds a candidate from the not-yet-started stream and aggregates it with `sActiveStreams`;
- the helper can call `AVAudioSession.setCategory:mode:options:error:` and can change `preferredOutputNumberOfChannels`;
- only `cubeb_ios_acquire_audio_session()`, called later from stream start, activates the session and commits the stream lease.

Therefore “activation is delayed until start” is accurate, but “session configuration is delayed until start” is not.

## Why this matters

`AVAudioSession` is process-wide. If a playback stream is already active and a second stream is merely being set up for capture or voice processing, the setup-time candidate can cause the shared category/mode/options to change before the new stream actually starts.

If setup later fails, or the stream is never started, the category/route configuration may remain changed even though no new active-stream lease was committed. If setup overlaps an existing playback stream, changing from `Playback` to `PlayAndRecord` (or changing preferred output channels) may cause route/configuration churn. Whether this produces an audible interruption depends on the device and AudioUnit behavior; this source inspection identifies a risk, not a measured dropout.

## Do not apply a simplistic fix

Removing setup-time configuration outright is not yet proven safe. The pinned Reynard cubeb setup path configures AudioUnits and stream formats using the current AVAudioSession route/sample-rate information. Moving all configuration to start could make those AudioUnits stale if category changes alter the route or hardware sample rate.

Likewise, returning failure whenever another stream is active could regress legitimate concurrent playback/capture functionality.

## Required engineering work

1. Trace every use of `cubeb_ios_session_sample_rate`, preferred input selection, output channel count, and current route during `audiounit_setup_stream`, `audiounit_configure_input`, and `audiounit_configure_output`.
2. Determine which session changes are required before AudioUnit creation and which can safely wait until start.
3. Define an explicit transition policy for:
   - idle -> playback;
   - playback -> additional playback;
   - playback -> capture/voice processing;
   - capture -> playback;
   - last owner release;
   - route change and media-services reset.
4. If a live category transition is required, verify how existing AudioUnits are reconfigured and whether the route callback serializes that transition before new callbacks run.
5. Add static invariants for the chosen policy and a physical-device regression test for starting/stopping capture while web playback and an external music app are already active.

## Status

This is an unresolved first-stage design risk. The existing static validator proves that activation and stream ownership are deferred; it does not prove that setup-time category/route changes are harmless.

No source behavior was changed by this audit. No compile or TIPA packaging is authorized by it.
