# 0.24.3 Baseline Audit

## Verified upstream identity

- Repository: https://github.com/minh-ton/reynard-browser
- Tag: `0.24.3`
- Tag commit: `7c091b9a7388bf3b7ae4a4809ce53cc02fb6d3d6`
- Release published: 2026-12-06
- Release assets include `Reynard-TrollStore.tipa`
- Xcode app target bundle ID in source: `com.minh-ton.Reynard`
- TIPA packaging script rewrites the app/helper/extension IDs after archive; the optimized build must override all three consistently.

## Important upstream change immediately before 0.24.3

The 0.24.3 tag contains the fix from commit `8e46e7af5990c120dd1806af778f01059af4366a`:

> Fix incorrect RunningBoard priority assertion on iOS 15 - 18 causing the GPU process to lose GPU access on background, and resulted in #579

The fix changes the iOS 15-18 non-interactive process tier from `Workspace-ForegroundSuspendable` to `Workspace-BackgroundActive`. This is a real lifecycle/GPU-process issue and must be preserved. Do not revert or replace this patch as a generic battery optimization.

The only other commit between 0.24.2 and 0.24.3 is the version bump to 0.24.3. The compare reports two changed files:
- `browser/Configuration/Reynard.xcconfig`
- `patches/ipc/glue/NSExtensionProcessPriority.mm.patch`

## Packaging findings

- `tools/release/build-app.sh` archives the Xcode scheme `Reynard` using `browser/Configuration/Reynard.xcconfig`.
- `tools/release/create-ipa.sh --trollstore` creates `dist/Reynard-TrollStore.tipa`.
- The packaging script hardcodes the main, helper, and OpenIn extension bundle identifiers. A private optimized build must replace these with a separate, internally consistent namespace.
- The app's URL scheme and some internal identifiers also refer to the upstream bundle ID; these need a targeted audit before changing the identifier.

## Crash and power investigation rules

- Do not guess at a crash root cause from a version number.
- Preserve upstream Gecko patches and JIT/background-media behavior until a reproducible test or crash report identifies a fault.
- No speculative timer, polling, refresh-loop, or global CPU throttling changes.
- Collect a crash report from Settings > Privacy & Security > Analytics & Improvements > Analytics Data (or the relevant crash reporter), including the complete .ips text.
- Record exact app version/build, iOS version, device, action immediately before the crash, and whether it is the main app or Reynard Helper process.

## Initial open questions

1. Does the user's 0.24.3 crash occur on launch, while opening/switching/closing tabs, during video playback, or after background/foreground transitions?
2. Is the crashing process `Reynard` or `Reynard Helper`?
3. Does it reproduce with JIT disabled and all add-ons disabled?
4. Does the crash report show jetsam/memory pressure, EXC_BAD_ACCESS, SIGABRT, watchdog termination, or another termination reason?
