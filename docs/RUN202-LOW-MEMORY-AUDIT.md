# Run 202 Low-Memory Source Audit

## Scope

Target device: iPhone 7, iOS 15, 2 GB RAM.
Baseline under test: Run #202.
Observed behavior: GPT input text appears promptly, but keyboard touch response becomes less responsive as the same conversation grows. A new GPT conversation is more responsive; Safari's address-bar input is noticeably more responsive.

These observations make page-size and WebContent/Gecko workload plausible contributors. They do not prove that the device is under OS memory pressure. No process-memory, jetsam, or memory-pressure trace has been collected.

## Findings

### Existing iOS memory-pressure path

The pinned Gecko overlay already wires iOS memory-pressure monitoring in `widget/uikit/nsAppShell.mm`:

- Parent process initializes `MemoryPressureMonitorIOS` with `HandleMemoryPressure`.
- `HandleMemoryPressure` forwards pressure to `nsAvailableMemoryWatcherBase::OnMemoryPressureChanged`.
- Critical pressure emits `GeckoView.DidReceiveCriticalMemoryPressure`.
- GPU process initializes the monitor with `HandleGPUMemoryPressure`; the GPU process sends a memory flush only on the transition into a non-normal pressure state.
- Monitor shutdown is connected to AppShell teardown.
- App backgrounding emits Gecko's `memory-pressure: heap-minimize` observer topic.

This means adding another generic memory-warning observer or unconditional cache purge would duplicate existing mechanisms and could cause avoidable reloading/re-decoding.

### Text-input hot path

The native text-input overlay already:
- pushes editable text-input state rather than requiring a synchronous content-process query for every state read;
- coalesces selection-geometry refreshes within a run-loop turn;
- now coalesces input-driven scroll-into-view requests with a 150 ms trailing-edge delay;
- cancels delayed selectors during text-input teardown.

However, each committed or marked-text edit still schedules selection-geometry refresh. On iOS 15 this eventually reaches UIKit's selection-rect update path. That path is a candidate for further profiling, but it must not be throttled blindly because caret movement, IME marked text, candidate UI, and selection handles depend on timely updates.

## Decisions

- Do not add a second memory-warning/purge loop.
- Do not clear persistent favicon data as a substitute for memory management.
- Do not discard conversation DOM or history to hide the cost.
- Do not change Gecko content-process count, JavaScript execution, or media behavior without measurements.
- Keep build workflow manual; this audit does not trigger a TIPA build.

## Evidence needed before a memory-specific runtime change

Collect on the same device and same page:
1. Main app, content process, and GPU process resident/physical footprint before and after a long conversation.
2. Whether iOS reports warning/critical memory pressure or a jetsam termination.
3. Whether keyboard lag correlates with memory growth, or instead occurs while memory remains stable.
4. A new-conversation versus long-conversation comparison with the same page zoom, keyboard, and network conditions.

If memory remains stable while input lag grows, prioritize DOM/layout/JavaScript and per-keystroke selection work. If pressure events or footprint growth correlate, trace the Gecko memory-pressure response and retained page resources before adding new cleanup behavior.

## Validation status

The source-level guard in `tools/validate-overrides.sh` now checks that the existing iOS memory-pressure integration remains present after Gecko patches are applied. This is a regression guard, not a measured memory reduction or device performance result.

## Follow-up audit: per-edit snapshot cost (2026-12-24)

### Confirmed call chain

The upstream Reynard 0.24.3 patch series supplies the `ContentEventHandler::QueryNativeTextInput` declaration and implementation. These are applied by the existing validation workflow's upstream `apply-patches.sh`; they are not missing from the build inputs.

The state-snapshot path is not free of content-side layout work:

1. The UIKit edit handlers call `SynchronizeTextInputState(false, true, true)` after committed text, marked text, and backward deletion.
2. The pushed-state lookup avoids a synchronous parent-to-content query when a newer snapshot is already available, but the snapshot itself must first be produced in the content process.
3. `BrowserChild::NotifyNativeTextInputStateChanged(true)` calls `RecvQueryNativeTextInput(NativeTextInputRequest(), &state)` before assigning the new sequence and sending the asynchronous snapshot.
4. `BrowserChild::RecvQueryNativeTextInput` constructs a new `ContentEventHandler` for the focused document and calls `QueryNativeTextInput`.
5. The upstream implementation begins with `InitCommon(eQuerySelectedText)`. Its default `aRequireFlush` is true; `InitCommon` calls `InitBasic(true)`, and `InitBasic` calls `mDocument->FlushPendingNotifications(FlushType::Layout)`.

Because a new handler is constructed for each receiver invocation, the `InitCommon` selection-cache early return does not avoid this initial layout flush. Therefore, a pushed snapshot can still include content-process layout-flush work on the edit path, even when UIKit later consumes the snapshot without synchronous fallback.

This is a concrete hot-path candidate, not yet a measured cause of the long-conversation slowdown. The flush may be required to keep caret, selection, and geometry snapshots correct; do not change its semantics before measuring.

### Measurement plan, revised

Measure two distinct costs rather than treating all queries as fallback:

- **Snapshot construction:** count and time the content-side `QueryNativeTextInput` invocation made by `NotifyNativeTextInputStateChanged`, including `InitCommon` and its layout flush.
- **Synchronous fallback:** count and time the parent-side `BrowserParent::QueryNativeTextInput` round trip reached when `NewerPushedTextInputState()` returns `Nothing()` and `SynchronizeTextInputState` falls back to a query.

First-pass counters should be per focused-input session and emitted only on focus loss/teardown, not once per key. Do not record text, URL, selection contents, or DOM identifiers. Track committed-text, marked-text, and backward-delete edits separately; snapshot count and total/max duration; fallback count and total/max duration; failed query count; and focus-session duration.

A second measurement pass may split the content-side duration into `InitCommon`/layout-flush time and the remaining snapshot-building time. The upstream Gecko 161.0.1 `TimeStamp::Now()` API is available in `mozglue/misc/TimeStamp.h`; `TimeDuration` supports elapsed-duration calculations. Gecko's `LazyLogModule`/ `MOZ_LOG` implementation writes to stderr by default, but it is runtime-configured and should not be assumed enabled in a TrollStore launch. Confirm a usable iOS log-capture path before choosing the output mechanism; a focus-session summary via the existing iOS logging path is preferable to per-edit log lines.

### Guardrails

- Do not remove or bypass `FlushPendingNotifications(FlushType::Layout)` yet.
- Do not disable synchronous fallback or change IME timing.
- Do not add per-keystroke `MOZ_LOG` output.
- Keep instrumentation behind an explicit diagnostic build switch or equivalent opt-in, and keep the normal hot path free of timing calls when diagnostics are off.
- Validate that counters reset at focus-generation boundaries and are flushed on teardown; mutation-test the opt-in guard and ensure no user text is logged.
- Continue to use the no-build validation workflow first. A diagnostic TIPA build requires the user's explicit instruction.


### Opt-in native text-input diagnostics implementation

The diagnostic instrumentation uses Gecko's `NativeTextInput` log module and records only numeric aggregates:

- Content process: state-snapshot query count, failed count, total duration, and maximum duration for the current focus session.
- UIKit/browser process: committed-text, marked-text, and ordinary backward-delete command counts, plus pushed-state synchronous fallback count, failed count, total query/IPC duration, and maximum duration for the current focus session.
- Edit counters are incremented only when the diagnostic module is enabled and are emitted with the fallback summary at focus change. They contain no text or selection data. The backward-delete counter covers the ordinary `DeleteCharBackward` command path, not every possible hardware-keyboard deletion route.

Timing and counter updates are gated by `MOZ_LOG_TEST(..., LogLevel::Info)`. With the module disabled, the per-edit paths do not call `TimeStamp::Now()` and do not update diagnostic counters. Summaries are emitted only at focus-session boundaries; no per-keystroke log lines are produced. No text, URL, selection contents, DOM identifiers, or typed characters are included.

Gecko 161.0.1's `LogModulePrefWatcher` supports changing module levels at runtime through the `logging.<module-name>` preference. Enable this module with the string preference `logging.NativeTextInput = "info"`. The built-in `logging.config.LOG_FILE` preference selects a writable log file; Gecko appends a PID suffix when needed so parent and content-process output do not collide. Device-side log extraction still needs confirmation on the actual TrollStore build before treating these numbers as performance evidence.

The initial snapshot timer intentionally covers the complete content-side query, including its layout flush. If snapshots prove expensive, a second, narrower measurement can isolate the flush without changing its semantics.
