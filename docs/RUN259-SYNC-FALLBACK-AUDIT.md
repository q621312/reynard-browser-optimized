# Run 259 Synchronous Text-State Fallback Audit

## Scope

This audit follows Run #259, which passed the no-build source validation. It examines whether the pushed native text-input snapshot path actually avoids synchronous content-process queries during ordinary typing.

Target observations remain:
- GPT input touch response degrades as the same conversation grows.
- A new conversation is more responsive.
- Safari's address-bar input remains more responsive.
- No process-footprint, memory-pressure, or Gecko-profiler trace has yet been collected.

## Confirmed source path

### 1. UIKit edit methods synchronize immediately

The committed-text path in `ChildView::insertText:` performs:

1. `TextInputHandler::InsertText(aText)`
2. `SynchronizeTextInputState(false, true, true)`
3. `scheduleSelectionScroll`
4. `selectionGeometryChanged`

The IME marked-text path in `setAttributedMarkedText:selectedRange:` uses the same synchronization mode after `SetMarkedText`.

The final `true` means synchronous query fallback is enabled.

### 2. Pushed-state lookup can miss the just-produced edit

`NewerPushedTextInputState()` obtains the latest `BrowserParent` snapshot and compares it with the cached state. If no newer pushed snapshot is available, it returns `Nothing()`.

When that happens, `SynchronizeTextInputState(false, true, true)` switches to `QueryNativeTextInput(NativeTextInputRequest(), reply)`.

That query uses synchronous IPC to the content process. The content-side `ContentEventHandler::QueryNativeTextInput` normally enters `InitCommon(eQuerySelectedText)`; `InitCommon` flushes pending layout notifications. Thus this fallback can reintroduce synchronous content-process and layout work after the edit.

### 3. The pushed snapshot is scheduled, not sent inline

The content-side `PuppetWidget::NotifyIMEOfTextChange` and `NotifyIMEOfSelectionChange` call `ScheduleNativeTextInputStateChanged()`. The scheduler dispatches a runnable to the current thread and coalesces notifications while one is pending. The runnable later calls `BrowserChild::NotifyNativeTextInputStateChanged(true)`, which queries the content state and sends the asynchronous `NativeTextInputStateChanged` message.

This creates a timing question: when UIKit's synchronous edit method returns to the parent process and immediately calls `SynchronizeTextInputState`, has the queued runnable already produced a newer snapshot, or does the synchronous fallback win the race?

The source alone does not prove the answer. IPC scheduling, nested event processing, and device timing can affect it.

## What is and is not established

Established:
- A synchronous fallback exists for both committed text and marked text.
- The fallback performs a content-process query.
- The ordinary query path can flush layout.
- The async pushed-state notification is queued after IME text/selection notifications.

Not established:
- How often the fallback executes during actual typing.
- Whether it executes once per committed character, only on occasional races, or mainly during marked-text composition.
- Whether this path is the dominant cause of long-conversation keyboard latency.
- Whether changing the fallback policy can preserve UIKit's immediate text, selection, caret, and IME expectations.

## Required measurement before changing behavior

On the same device and build, compare a new GPT conversation with the long conversation:

1. Count committed-text and marked-text edit callbacks.
2. Count `NewerPushedTextInputState()` hits versus `Nothing()` results.
3. Count synchronous `QueryNativeTextInput` fallback calls from `SynchronizeTextInputState`.
4. Attribute time spent in the content-process query and `FlushPendingNotifications(FlushType::Layout)`.
5. Separately record main-app, content, and GPU process footprint and any memory-pressure events.

The most useful first measurement is the fallback-hit ratio:
`fallback queries / (committed-text edits + marked-text edits)`.

If fallback is rare, do not optimize this path. If it is frequent and expensive, investigate an ordering-safe way to make the pushed snapshot available before UIKit reads updated text/selection. Do not simply disable fallback: UIKit can synchronously ask for the new text and caret immediately after `insertText:` or marked-text updates.

## Decision

No runtime behavior is changed by this audit. In particular:
- Keep synchronous fallback until evidence proves a safe replacement.
- Do not delay caret, selection, marked-text, or Chinese IME updates.
- Do not add another generic memory cleanup path.
- Do not trigger a TIPA build automatically.

## Validation status

Run #259 passed the full no-build validation, including patch application, source coverage, GPT input invariants, and mutation tests. This document records a source-level hypothesis and a measurement plan, not a measured performance result.
