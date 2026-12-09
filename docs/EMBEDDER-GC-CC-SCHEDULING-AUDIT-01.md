# Gecko Embedder GC / Cycle Collector Scheduling Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `dom/base/CCGCScheduler.cpp`
  - `dom/base/CCGCScheduler.h`
  - `dom/base/TimeoutManager.cpp`
  - `layout/base/nsRefreshDriver.cpp`
  - `js/src/gc/Scheduling.h`

## 1. Gecko embedder already coordinates GC with process scheduling

The CCGC scheduler source documents a state machine:
- JS engine can initiate GC internally;
- Gecko can poke zone, full or shrinking GC;
- memory-pressure listeners can request collection;
- content processes may ask the parent IdleScheduler whether a major GC can start;
- the parent queues requests to avoid too many simultaneous collections overwhelming CPU cores;
- incremental slices are then scheduled through the GC runner.

This is a deliberate system-level CPU scheduling policy. Starting more GCs or changing slice timing without considering parent scheduling can increase contention across content processes.

## 2. Shrinking GC is tied to user inactivity

`PokeShrinkingGC()` is documented as a delayed operation used when the user is inactive. Before it runs, the scheduler checks whether the user became active again; if so, it cancels shrinking work unless a regular GC is independently required.

This is relevant to mobile power behavior, but does not justify forcing shrinking GC on every background transition. Repeated shrinking can discard reusable memory/JIT code and create later reallocation or recompilation work.

## 3. GC slices are measured against idle deadlines

`NoteGCSliceEnd()` records major-GC and non-idle major-GC durations. The scheduler tracks whether a slice began within a predicted idle period and how much work overran that deadline. This provides a built-in measurement path; a new always-on timing loop is unnecessary.

## 4. Cycle collector and forget-skippable cadence

The pinned source defines:
- 6-second CC delay after GC;
- 250 ms skippable CC delay;
- minimum 2-second spacing between forget-skippable cycles;
- 2 ms forget-skippable slice hint;
- 250 ms incremental-CC inter-slice delay;
- 3 ms timer-driven incremental-CC slice budget;
- 2 ms idle incremental-CC slice budget;
- 2-second maximum incremental-CC duration;
- 2-minute forced CC interval under a purple-buffer threshold condition.

These are global Gecko defaults, not proof that every page continuously consumes these budgets. They should not be shortened or lengthened globally without measuring actual CC frequency, duration and retained memory.

## 5. Timeout and refresh scheduling interaction

The prior audit established:
- timeout execution has bounded callback bursts and foreground/background execution budgets;
- audio-playing contexts are treated as active;
- inactive refresh drivers use one-at-a-time ticks, exponential backoff and can become quiet after a configured threshold;
- foreground refresh uses Vsync when available and has deliberate catch-up/extra-tick logic for responsiveness.

A mobile-specific change must preserve the distinction between:
- visible foreground live playback;
- hidden/background tabs;
- audio-only pages;
- PiP/media playback;
- frozen/suspended documents.

## 6. No global scheduler changes are justified yet

No changes are proposed to:
- GC/CC delays or slice budgets;
- parent IdleScheduler admission;
- shrinking-GC delay or activation cancellation;
- foreground Vsync refresh rate;
- inactive refresh backoff;
- timer budgets.

The next meaningful step is a bounded profiling run on the actual live page, collecting aggregate GC/CC counts and durations, refresh-driver tick/phase counts, timer callback time, CPU and thermal state. Existing Gecko Profiler/PerfStats facilities should be preferred over custom per-frame instrumentation.

## Validation status

- Exact pinned source inspected: yes.
- Existing scheduler policy documented: yes.
- Static preference defaults for every relevant iOS build configuration: not fully verified.
- Performance bottleneck demonstrated: no.
- Patch implemented: no.
- Build/device validation: not applicable.
- Thermal/power improvement measured: no.
