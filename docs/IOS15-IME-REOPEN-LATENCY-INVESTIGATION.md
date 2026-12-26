# iOS 15 IME Reopen Latency Investigation

## Device evidence

Run 201 was tested on both iPhone 6s and iPhone 7, both running iOS 15. The user confirmed the same behavior on both devices:

- English letters are noticeably more responsive than Chinese pinyin input.
- Chinese pinyin is already delayed before a candidate is selected.
- After the keyboard remains open and input continues, the delay gradually becomes less severe.
- Dismissing and reopening the keyboard reproduces the severe initial delay every time; recovery takes roughly 10–30 seconds.
- Pasting ordinary text has not been established as a general problem. Special-font / stylized Unicode text paste can stall for about 10 seconds and must be tracked separately.

This cross-device reproduction lowers the priority of an iPhone 6s-only memory-capacity explanation. It does not prove that memory pressure is absent.

## Source findings

The current native input path in the tested baseline has these relevant behaviors:

1. `ChildView::setAttributedMarkedText:` dispatches every IME marked-text update through `TextInputHandler::SetMarkedText`.
2. After each successful marked-text edit, it calls `SynchronizeTextInputState(false, true, true)`, schedules a trailing-edge selection scroll, and schedules a coalesced selection-geometry refresh.
3. The synchronous native composition receiver publishes a post-edit snapshot before returning. This closes the deferred-runnable ordering gap documented in the earlier audit.
4. Snapshot construction calls `ContentEventHandler::QueryNativeTextInput`. Its current `State` query initializes selection state, reads text and selection, computes editor bounds, caret geometry, and selection geometry.
5. The `ContentEventHandler::InitCommon` path defaults to flushing pending layout notifications. A new stack-scoped handler is constructed for each snapshot, so its per-instance selection cache cannot amortize that initialization across edits.
6. The pushed-state synchronous fallback remains enabled intentionally for correctness. Do not disable it or defer marked-text updates without a replacement that preserves UIKit's immediate text, selection, caret, and candidate-window expectations.

The strongest source-level hot-path candidate is therefore repeated content-side snapshot construction and layout/geometry work during marked-text composition. This is a hypothesis supported by the call chain, not a measured attribution of the device delay.

## Optimization direction

Work in small, independently validated stages:

1. Preserve the tested 201 baseline and the existing synchronous fallback.
2. First add or use per-focus-session measurements to separate:
   - marked-text and committed-text edit counts;
   - post-edit snapshot count and total / maximum duration;
   - synchronous fallback count and total / maximum duration;
   - query failures.
3. Prototype a state-versus-geometry split only if it can preserve fresh IME text and selection synchronously while keeping caret and candidate geometry correct. A state-only snapshot must not be mistaken for a complete geometry snapshot.
4. Keep geometry refresh, selection scroll, and keyboard-context updates independently coalesced. Do not throttle candidate, caret, or selection updates blindly.
5. Treat special-font Unicode paste as a separate workload; do not conflate it with ordinary Chinese composition.
6. Run source validation and mutation tests before any build. No TIPA compilation is authorized by this investigation.

## Acceptance tests

On both iPhone 6s and iPhone 7 running iOS 15:

- Chinese pinyin remains responsive from the first keystroke after keyboard presentation.
- Reopening the keyboard does not reintroduce a 10–30 second lag window.
- Candidate selection, composition commit, backspace within marked text, cursor movement, and caret/candidate positioning remain correct.
- English input, ordinary paste, special-font Unicode paste, and long-conversation input are tested separately.
- No regressions to normal browsing, page scrolling, or iOS 16 behavior.

## First implementation stage: opt-in InitCommon timing

A diagnostic-only overlay now measures the duration of `ContentEventHandler::InitCommon` for `NativeTextInputQuery::State` requests. The measurement is enabled only when the existing `NativeTextInput` log module is set to Info.

The content process aggregates count, total duration, and maximum duration into the existing per-focus-session snapshot summary. It does not emit per-keystroke log lines or record typed text, candidate text, URLs, selection contents, or DOM identifiers. With diagnostics disabled, the new path does not call `TimeStamp::Now()` or update the counters.

This separates the initialization/layout-flush portion from the existing full snapshot duration. It is intended to establish whether repeated state-query initialization is expensive before changing geometry freshness or IME synchronization semantics.

The patch-series syntax was checked locally with `git apply --numstat`. Full overlay application, source validation, mutation tests, and device performance validation are still pending. No build was started.

## Refined hot-path finding: marked-text updates publish full state synchronously

A second source pass identified a stronger workload-specific candidate than the initialization cost alone:

1. UIKit `ChildView::setAttributedMarkedText:` calls `TextInputHandler::SetMarkedText`.
2. The synchronous `BrowserChild::RecvNativeCompositionEvent` handler dispatches the composition event and, through `zz-sync-native-text-state-publish.patch`, immediately calls `PuppetWidget::PublishNativeTextInputStateAfterSynchronousEdit`.
3. That method immediately calls `NotifyNativeTextInputStateChanged(true)`, which constructs a fresh `NativeTextInputRequest` and runs a full `NativeTextInputQuery::State` query.
4. The State query does more than return marked text and selection: it also runs `OnQueryEditorRect`, clipping/scroll-reference work, and editor/selection state collection.
5. After the synchronous composition call returns, `setAttributedMarkedText:` calls `SynchronizeTextInputState(false, true, true)`. If the pushed snapshot is unavailable or stale, the fallback path can perform another synchronous query.

This means Chinese IME composition updates can trigger a full native state snapshot on every marked-text event, and potentially a synchronous fallback as well. English typing does not exercise the same repeated marked-text update pattern. This call-chain match is a stronger explanation for the language-specific symptom, but device timing logs are still needed to quantify it.

## Candidate optimization (not yet applied)

Do not simply remove synchronous publication after composition: the parent must have fresh marked text and selection before UIKit resumes, and the current fallback exists to protect that ordering.

The safe direction to investigate is a distinct lightweight composition-state snapshot that returns current text, selection, and editability without recomputing stable editor/clip geometry. The parent should preserve the last valid geometry snapshot and mark geometry dirty; geometry must then be refreshed through the existing Appearance/Caret paths when actually needed. A full snapshot remains mandatory on focus changes and whenever no valid cached geometry exists.

This design is not yet implemented. Before changing IPC structures or geometry freshness, use the diagnostic counters to establish (a) full snapshot count/duration per marked-text session, (b) InitCommon share of that duration, and (c) pushed-state fallback frequency. Keep the iOS 15 candidate/caret placement, composition commit, backspace, cursor movement, and selection behavior as hard acceptance gates.

## Second implementation stage: composition-only state snapshots

A separate patch, `zzzz-native-ime-composition-state-only.patch`, prototypes a lightweight `CompositionState` query:

- Only `eCompositionChange` events use it. Composition start/end, focus changes, normal edits, and deferred state updates continue to request full State snapshots.
- The content process still synchronously returns current editability, marked text, and selection, but skips `OnQueryEditorRect` and the associated editor/clip geometry work.
- The parent-side TextInputHandler merges the fresh text/selection with the last valid geometry snapshot. If there is no cached geometry or geometry has been explicitly invalidated, it performs a full State query instead.
- Caret and selection geometry remain available through their existing dedicated queries; position/scroll invalidation continues to force a full refresh when required.
- The `mGeometryIncluded` flag is serialized with the native reply so a partial snapshot cannot silently overwrite a complete cached geometry record.
- InitCommon timing now includes both full State and CompositionState queries.

This is a guarded optimization prototype, not yet accepted as a final fix. The no-build workflow must verify patch application, source invariants, and mutation tests. A compiled diagnostic/optimization IPA and real iPhone 6s/7 testing are still required before claiming a performance improvement.

The state-only merge now distinguishes three cache states: valid cached geometry is reused; explicitly invalidated geometry is refreshed with the lighter `Appearance` query; and geometry that is absent on cold focus falls back to a full `State` query. During asynchronous scrolling it retains the last valid geometry and keeps the dirty flag set, avoiding a synchronous layout refresh in the middle of scrolling.
