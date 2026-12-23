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
