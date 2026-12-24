# Run 300 Nested Snapshot and Backward-Deletion Audit

## Scope

This follow-up reconciles the Run 262 deferred-runnable analysis with the later Run 284 synchronous publisher. It also addresses the separate ordinary backward-deletion path that previously performed an unconditional synchronous query.

## Corrected ordering model

Run 262 correctly described the original deferred path: IME notifications queue a runnable, and that runnable cannot run on the content thread until the current synchronous edit handler returns.

Run 284 added a second, explicit path:

1. A synchronous native edit receiver dispatches the edit.
2. Before returning its synchronous IPC reply, the receiver calls `PuppetWidget::PublishNativeTextInputStateAfterSynchronousEdit()`.
3. The wrapper calls `NotifyNativeTextInputStateChanged(true)` only while the widget is alive and editable.
4. `PuppetWidget::NotifyNativeTextInputStateChanged` advances the update generation and clears the pending latch, invalidating the queued deferred runnable.
5. `BrowserChild::NotifyNativeTextInputStateChanged(true)` queries the post-edit state locally, advances the actor-local sequence, and sends `NativeTextInputStateChanged`.
6. The state message is declared `[Nested=inside_cpow]`; the native edit requests are `[Nested=inside_sync]`. This is the protocol path intended to let the parent process the fresh snapshot while waiting for the synchronous edit reply.

Therefore, the Run 262 statement that the freshly edited snapshot cannot arrive before the immediate UIKit synchronization applies only to the deferred-runnable path. It is no longer a complete description of the current implementation. The current source has a synchronous-reply publication path specifically intended to close that ordering gap.

This is a source/protocol conclusion, not a measured device hit-rate or latency result. It still requires validation against the applied source and device behavior.

## Backward deletion gap

The ordinary `ChildView::deleteBackward:` path previously called `SynchronizeTextInputState()` with default arguments after `HandleCommand(Command::DeleteCharBackward)`. That bypassed the pushed-state lookup even though the synchronous native key receiver publishes a post-edit snapshot for Backspace.

The branch now changes this path to:

- prefer `SynchronizeTextInputState(false, true, true)`;
- retain the synchronous query as a correctness fallback when no usable newer snapshot exists;
- use the existing 150 ms trailing-edge selection-scroll scheduler;
- use `selectionGeometryChanged` rather than forcing an immediate selection-scroll query.

The marked-text deletion branch remains unchanged: it edits the composition through `setMarkedText`, which already uses the pushed-state synchronization path. Physical-delete handling remains on its existing early-return path.

## Safety properties retained

- The synchronous query fallback remains enabled.
- No text, selection, marked-text, or caret data is deferred by this change.
- Invalid or stale pushed snapshots continue to fall back safely.
- The queued state-update generation/latch invalidation remains centralized in `PuppetWidget::NotifyNativeTextInputStateChanged`.
- No text contents or user-entered data are logged.
- No memory-cleanup mechanism was added.

## Validation required

The no-build Run 300 workflow must verify patch application, source coverage, GPT input invariants, and a mutation that restores the old unconditional backward-deletion query and immediate scroll. Passing source validation does not replace iOS 15/16 device testing.

## Build status

No IPA build was started. Compilation remains gated on explicit user authorization.
