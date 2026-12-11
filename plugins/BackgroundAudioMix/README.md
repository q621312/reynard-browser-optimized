# BackgroundAudioMix for Reynard

TrollFools-injectable arm64 tweak for Reynard bundle ID `com.r2`.

## What it changes

- Hooks the three public `AVAudioSession` category setters.
- Adds `AVAudioSessionCategoryOptionMixWithOthers` only when Reynard selects the `Playback` category.
- Preserves existing category options and mode.
- Does not activate/deactivate the audio session, create timers, or run a background worker.
- Does not modify recording / `PlayAndRecord` sessions.

## Build

The GitHub Actions workflow builds an arm64 iOS 13.0+ dylib and packages both a Debian package and a ZIP for TrollFools. The ZIP contains the dylib and its matching filter plist at the archive root.

## Important limitation

This is the independent mixing layer. It does not repair Gecko/libcubeb stream ownership leaks or incorrect AVAudioSession deactivation. Those lifecycle defects are being fixed separately in the Reynard overlay; this tweak must not guess when the final media stream has stopped and deactivate a session that another stream still owns.

Target: Reynard `com.r2`, iOS 15+ (deployment target 13.0).
