# Run 262 Synchronous Edit / Deferred Snapshot Ordering Audit

## Executive finding

The earlier Run 259 audit described a possible race between UIKit's immediate post-edit synchronization and the content-side queued snapshot. Inspection of the complete Reynard 0.24.3 patch series makes the ordering substantially stronger:

**For the synchronous native edit IPC paths, the state-update runnable is queued while the content process is servicing the synchronous IPC. The parent-side UIKit method resumes as soon as that IPC reply returns and immediately calls `SynchronizeTextInputState(false, true, true)`. The queued runnable cannot execute on the content thread until the current IPC handler unwinds and the event loop runs again.**

Therefore, the freshly edited snapshot cannot be delivered by the current deferred-runnable path before the immediate parent-side synchronization. After the first usable pushed snapshot, the parent-side lookup will normally see only the previous sequence and take its synchronous query fallback. This is a source-order conclusion, not a device timing measurement; unusual paths that do not produce the expected IME notifications may differ.

## Verified call paths

### Committed text

1. `ChildView::insertText:` calls `TextInputHandler::InsertText(aText)`.
2. On the content-command insertion route, `TextInputHandler::InsertText` dispatches `eContentCommandInsertText` through the widget.
3. On UIKit, `BrowserParent::SendInsertText` uses `PBrowserParent::SendNativeInsertText`; the corresponding `NativeInsertText` IPDL message is synchronous.
4. Other native-key input routes use the synchronous `NativeKeyEvent` message when the key event requires a reply. The content-side handler dispatches the key event before returning the synchronous reply.
5. During the content event dispatch, `PuppetWidget::NotifyIMEOfTextChange` (and selection change when emitted) calls `ScheduleNativeTextInputStateChanged()`.
6. That method sets the pending latch and calls `NS_DispatchToCurrentThread`; the runnable later calls `BrowserChild::NotifyNativeTextInputStateChanged(true)` and sends the async snapshot.
7. The parent-side `insertText:` method immediately calls `SynchronizeTextInputState(false, true, true)` after `InsertText` returns.

### Marked text / IME composition

1. `ChildView::setAttributedMarkedText:selectedRange:` calls `TextInputHandler::SetMarkedText`.
2. `SetMarkedText` flushes the pending composition through `TextEventDispatcher`.
3. UIKit's `BrowserParent::SendCompositionEvent` uses `SendNativeCompositionEvent`; the IPDL message is synchronous.
4. The content-side composition dispatch emits IME text/selection notifications. Their snapshot task is queued with `NS_DispatchToCurrentThread`.
5. The parent-side marked-text method immediately calls `SynchronizeTextInputState(false, true, true)` after `SetMarkedText` returns.

## Why the deferred snapshot loses this race

The async snapshot is not sent at the point of `NotifyIMEOfTextChange`; it is sent only from the queued runnable. The synchronous native event request cannot finish until its content-side handler returns. The parent then resumes its current UIKit call stack and performs the pushed-state lookup before the content thread has returned to its event loop to execute that runnable.

The IPDL declaration permits the async state message to be nested, but that does not help when the child has not sent the message yet. The current implementation queues the send rather than sending it inline.

The synchronous fallback then calls `BrowserParent::QueryNativeTextInput`, which sends another synchronous query to the content process. The content-side query runs `ContentEventHandler::QueryNativeTextInput` and can flush pending layout notifications.

This explains structurally why the intended async-push optimization may still incur an extra synchronous round trip after each edit. It does **not** establish the actual frequency, wall time, or share of total keyboard latency on a device.

## Design direction: return the post-edit snapshot with the synchronous edit reply

The safest candidate to investigate is to piggyback the post-dispatch text-input state on the synchronous native edit IPC response, rather than trying to make the deferred runnable run sooner.

Candidate message paths requiring coverage:

- `NativeKeyEvent` (committed text entered through native key handling);
- `NativeInsertText` (content-command insertion);
- `NativeCompositionEvent` (marked-text composition).

For each path, the content-side handler would dispatch the edit first, then query the resulting text-input state before completing the synchronous reply. The parent would transform and cache that returned state on the corresponding `BrowserParent`. The existing `SynchronizeTextInputState` could then consume the new sequence without issuing a second sync query.

This is only a design candidate. Before implementation, verify:
- that each handler can query the focused editor after dispatch without re-entering an unsafe event/IME state;
- that the query's layout flush is safe at that exact post-dispatch point;
- that nested synchronous IPC restrictions allow the state query to be performed locally in the child handler without another IPC;
- that focus changes, failed dispatch, blur, tab switching, and destroyed actors cannot publish stale snapshots;
- that the returned snapshot includes the current selection, marked-text state, caret geometry, and sequence consistently;
- that physical keyboard, software keyboard, dictation, deletion, and Chinese IME paths are all covered.

Do not remove the synchronous fallback until all paths have an ordering-safe returned snapshot and device tests confirm text, caret, selection, marked text, Chinese candidate composition, and focus transitions.

## Measurement implications

The structural ordering indicates that counting fallback calls is still valuable, but the source path already identifies a deterministic reason for misses on these synchronous edit routes. Instrumentation should now focus on:
- count of each synchronous edit message by type;
- whether a post-edit snapshot was returned and accepted;
- fallback count and duration;
- content-side post-dispatch query and layout-flush duration;
- end-to-end UIKit edit callback duration.

Avoid logging text, candidate contents, URLs, or other user-entered content. Prefer counters and durations only.

## Decision

- No runtime code changed in this audit.
- Keep the deferred coalescing scheduler and synchronous fallback unchanged for now.
- Do not add a second generic memory cleanup path.
- No IPA build was started.
- Next engineering step: inspect the Gecko 0.24.3 IPC and ContentEventHandler reentrancy constraints, then prototype the snapshot-in-sync-reply design behind validator and mutation coverage. Only compile after source validation passes and the user explicitly authorizes compilation.
