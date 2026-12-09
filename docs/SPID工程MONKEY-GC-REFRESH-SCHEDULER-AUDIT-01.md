# SpiderMonkey GC and Rendering Scheduler Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `js/src/gc/Scheduling.h`
  - `js/src/gc/GC.cpp`
  - `js/src/gc/GCRuntime.h`
  - `dom/base/TimeoutManager.cpp`
  - `layout/base/nsRefreshDriver.cpp`

## 1. SpiderMonkey GC scheduling is multi-factor and embedder-aware

The pinned `js/src/gc/Scheduling.h` explicitly describes GC scheduling as a balance between:
- allocation and retained heap size;
- C-heap/malloc pressure;
- fragmentation and platform memory limits;
- page lifecycle signals from the embedder;
- responsiveness and incremental collection progress.

The documented trigger categories include:
- embedding hints such as `LOAD_END`, `PAGE_HIDE`, and `SET_NEW_DOCUMENT`;
- known-work opportunities such as `INTER_SLICE_GC` and `REFRESH_FRAME`;
- correctness and shutdown reasons;
- emergency memory pressure and last-ditch OOM;
- heap and malloc trigger thresholds (`MAYBEGC`, `ALLOC_TRIGGER`, `TOO_MUCH_MALLOC`).

This means a blanket "run GC less often" patch is unsafe. It could increase retained memory, fragmentation, OOM risk, or force more expensive last-ditch collection later.

## 2. Incremental and background GC work is already part of the runtime

The pinned `GCRuntime.h` defines distinct background tasks for:
- concurrent/background marking;
- background unmarking;
- background sweeping;
- background freeing;
- background allocation;
- background decommit.

The runtime also maintains helper/marking thread counts and GC state. These mechanisms exist to move work off the main thread and manage memory lifecycle. Reducing thread counts or disabling background tasks is not automatically a power optimization; it may move work onto the UI thread or extend the period in which the device remains active.

## 3. GC code paths that deserve measurement, not arbitrary tuning

The pinned `GC.cpp` shows memory reclamation and cache purging in runtime/zone/realm sweeps, including:
- atom, external-string and function-to-string caches;
- bound-prefix and shape caches;
- temporary LIFO/frontend/interpreter allocations;
- JIT-code preservation decisions.

The JIT preservation logic considers dying-realm hints, explicit preservation, recent animation and recent code discard. A generic "discard JIT code more aggressively" patch could cause recompilation churn and higher CPU use on continuously active pages.

No GC threshold, nursery size, helper-thread count, or JIT policy change is proposed by this audit. These require profiling on representative devices and pages.

## 4. Gecko already bounds timer callback bursts

In `TimeoutManager::RunTimeout()`, Gecko:
- computes a maximum consecutive callback time from `dom.timeout.max_consecutive_callbacks_ms`;
- limits the initial expired-timer discovery phase to a fraction of that budget;
- amortizes clock reads by checking elapsed time every 100 timers;
- schedules the next deadline before invoking page callbacks;
- respects suspended windows and execution budgets.

The timer manager also uses separate foreground/background budget regeneration and maximum-budget preferences. `IsActive()` treats chrome contexts and windows/workers playing audio as active, including in the background.

Implication: do not add a second generic timer throttle. It risks breaking audio playback, live pages, worker coordination and site behavior while duplicating existing controls.

## 5. RefreshDriver already has an inactive-document backoff mechanism

In `nsRefreshDriver.cpp`, `InactiveRefreshDriverTimer`:
- ticks inactive refresh drivers one at a time;
- starts at a base throttled interval;
- doubles the interval after cycling through all inactive drivers;
- can stop scheduling after a configured disable threshold until a new driver is added.

The normal refresh timer uses Vsync when available. The source also explicitly handles extra/catch-up ticks for responsiveness and documents rendering phases including animation/video-frame callbacks, layout, paint and observations.

Implication: do not globally lower the refresh rate or disable catch-up/extra ticks. First determine whether the live player document is considered inactive and whether the player uses a canvas/WebGL animation loop. A foreground visible live player should not be accidentally treated as a background document.

## 6. Potential optimization targets — evidence required

The source suggests several measurement targets:
1. GC reason and phase distribution during a fixed live-stream session.
2. Main-thread GC pauses versus background marking/sweeping work.
3. JS allocation rate and malloc trigger frequency during steady-state playback.
4. Number and duration of RefreshDriver ticks and rendering phases.
5. Timer callback execution time and callback count by page context.
6. Whether inactive refresh-driver throttling is actually engaged for background tabs.
7. JIT code discard/recompile churn during long playback.

Any instrumentation must be opt-in, aggregated and sampled. No per-frame logging or continuous polling should be introduced into production.

## Decision

No code patch is proposed.

Do not:
- raise GC thresholds blindly;
- disable incremental/concurrent GC;
- reduce helper-thread counts without evidence;
- disable JIT by default;
- globally throttle foreground requestAnimationFrame;
- suppress media callbacks or background audio timers.

Next audit: inspect the pinned Gecko embedder's GC scheduling hooks and exact static preference defaults used by the iOS build, then define a small opt-in profiling method. Only after measurements should a narrow optimization be considered.

## Validation status

- Exact pinned source inspected: yes.
- Existing scheduling mechanisms documented: yes.
- Performance regression demonstrated: no.
- Patch implemented: no.
- Patch application/build/device test: not applicable.
- Thermal/power improvement measured: no.
