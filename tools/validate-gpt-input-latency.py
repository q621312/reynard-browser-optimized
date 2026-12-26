#!/usr/bin/env python3
"""Focused source invariants for the Run #40 GPT text-input latency port.

This is a source-level gate only. It does not replace an iOS compiler build or
IME/device testing.
"""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".") / "engine/firefox"
paths = {
    "child": root / "dom/ipc/BrowserChild.cpp",
    "child_h": root / "dom/ipc/BrowserChild.h",
    "parent": root / "dom/ipc/BrowserParent.cpp",
    "parent_h": root / "dom/ipc/BrowserParent.h",
    "ipdl": root / "dom/ipc/PBrowser.ipdl",
    "puppet": root / "widget/PuppetWidget.cpp",
    "puppet_h": root / "widget/PuppetWidget.h",
    "handler_h": root / "widget/uikit/TextInputHandler.h",
    "editable": root / "widget/uikit/GeckoEditableSupport.mm",
    "editable_h": root / "widget/uikit/GeckoEditableSupport.h",
    "text_drag": root / "widget/uikit/GeckoTextDragSupport.mm",
    "native": root / "widget/NativeTextInput.h",
    "native_ipc": root / "widget/nsGUIEventIPC.h",
    "content_event": root / "dom/events/ContentEventHandler.cpp",
}
missing = [f"{name}: {path}" for name, path in paths.items() if not path.is_file()]
if missing:
    raise SystemExit("Missing source files:\n  " + "\n  ".join(missing))
src = {name: path.read_text(errors="replace") for name, path in paths.items()}
errors = []

def require(name, pattern, message, regex=False):
    ok = re.search(pattern, src[name], re.S) if regex else pattern in src[name]
    if not ok:
        errors.append(message)

# Versioned state snapshots are pushed asynchronously; no per-keystroke
# line-boundary fan-out is allowed on the content-process update path.
require("child", "state.mSequence = ++mNativeTextInputSequence;",
        "Text-input snapshot sequence is not monotonically incremented")
require("child", "SendNativeTextInputStateChanged(state);",
        "Content process does not publish text-input state")
require("ipdl", "[Nested=inside_cpow] async NativeTextInputStateChanged(NativeTextInputReply state);",
        "Async text-input snapshots must be nestable inside synchronous native edit IPC")
for message in (
    "NativeKeyEvent(",
    "NativeCompositionEvent(",
    "NativeSelectionEvent(",
    "NativeSimpleContentCommandEvent(",
    "NativeInsertText(",
):
    require("ipdl", "[Nested=inside_sync] sync " + message,
            f"{message[:-1]} must remain a synchronous nested native edit IPC")
require("child", "mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit();",
        "Post-edit publisher does not cancel the deferred task and publish immediately")

# Native edit handlers must publish after dispatch but before their synchronous
# IPC handler returns. The existing inside_cpow async message is nested above
# the inside_sync native edit request and can be dispatched by the waiting parent.
native_edit_handlers = (
    ("RecvNativeKeyEvent", "HandleRealKeyEvent", "mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit"),
    ("RecvNativeCompositionEvent", "RecvCompositionEvent", "mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit"),
    ("RecvNativeSelectionEvent", "DispatchWidgetEventViaAPZ", "mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit"),
    ("RecvNativeSimpleContentCommandEvent", "RecvSimpleContentCommandEvent", "mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit"),
    ("RecvNativeInsertText", "RecvInsertText", "mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit"),
)
for method, dispatch_token, publish_token in native_edit_handlers:
    match = re.search(
        r"mozilla::ipc::IPCResult BrowserChild::" + method +
        r"\([^)]*\) \{(?P<body>.*?)\n\}",
        src["child"], re.S
    )
    if not match:
        errors.append(f"{method} synchronous edit handler could not be located")
        continue
    body = match.group("body")
    if dispatch_token not in body or publish_token not in body or not (
        body.find(dispatch_token) < body.find(publish_token)
    ):
        errors.append(
            f"{method} must publish a fresh native text-input snapshot after dispatch"
        )
key_handler = re.search(
    r"mozilla::ipc::IPCResult BrowserChild::RecvNativeKeyEvent\([^)]*\) \{(?P<body>.*?)\n\}",
    src["child"], re.S
)
if key_handler and not (
    "aEvent.mMessage == eKeyPress" in key_handler.group("body") and
    "KEY_NAME_INDEX_Backspace" in key_handler.group("body")
):
    errors.append("Native key snapshot publishing must be limited to committed text and backward deletion")
require("child", r"void BrowserChild::NotifyNativeTextInputStateChanged\(bool aHasFocus\).*?state\.mSequence = \+\+mNativeTextInputSequence;",
        "Text-input state update function is missing or malformed", regex=True)
if "AppendNativeTextInputLineBoundaries" in src["child"] or "AppendNativeTextInputLineBoundaries" in src["child_h"]:
    errors.append("Per-update line-boundary precomputation remains in the input hot path")

# The legacy RecvRealKeyEvent path has no synchronous out-parameters;
# only the native synchronous IPC path supplies the reply-state pointers.
require("child", "return HandleRealKeyEvent(aEvent, aUUID, nullptr, nullptr);",
        "Legacy key-event wrapper must call the shared handler with null reply outputs")
require("child", "HandleRealKeyEvent(aEvent, aUUID, aDefaultPrevented,\n                         aDefaultPreventedByContent);",
        "Native key-event IPC must pass both reply-state outputs to the shared handler")

# The out-of-line shared key handler must have a matching in-class declaration.
child_header = src["child_h"]
child_class_start = child_header.find("class BrowserChild final")
child_class_end = child_header.find("\n};", child_class_start)
if child_class_start < 0 or child_class_end < 0:
    errors.append("BrowserChild class boundary could not be identified")
else:
    child_class = child_header[child_class_start:child_class_end]
    handler_decl = "HandleRealKeyEvent(\n      const mozilla::WidgetKeyboardEvent& aEvent, const nsID& aUUID,"
    if child_class.count(handler_decl) != 1 or child_header.count(handler_decl) != 1:
        errors.append("BrowserChild must declare HandleRealKeyEvent exactly once inside the class")

# Normal key events must stay on the asynchronous priority-aware route. Only
# events explicitly waiting for a remote reply may use the synchronous route.
require("parent", "const bool waitingForReply = aEvent.IsWaitingReplyFromRemoteProcess();",
        "Key-event path does not capture the reply requirement")
require("parent", r"if \(waitingForReply\).*?SendNativeKeyEvent",
        "Synchronous native key IPC is not restricted to waiting-for-reply events", regex=True)
require("parent", r"else\s*\{\s*ok = Manager\(\)->IsInputPriorityEventEnabled\(\).*?SendRealKeyEvent",
        "Ordinary key events no longer use the asynchronous event path", regex=True)

# Parent cache and transformed geometry.
require("parent", "BrowserParent::RecvNativeTextInputStateChanged(",
        "Parent text-input state receiver is missing")
require("parent", "if (aState.mSequence <= mNativeTextInputState.mSequence) {",
        "Parent snapshot receiver does not reject stale or duplicate sequence numbers");
require("parent", r"if \(aState\.mSequence <= mNativeTextInputState\.mSequence\) \{[\s\S]*?return IPC_OK\(\);[\s\S]*?if \(!offset\) \{[\s\S]*?mNativeTextInputState = NativeTextInputReply\(\);[\s\S]*?mNativeTextInputState\.mSequence = aState\.mSequence;[\s\S]*?return IPC_OK\(\);[\s\S]*?\}[\s\S]*?mNativeTextInputState = aState;",
        "Parent must reject stale snapshots and preserve the sequence watermark when geometry is unavailable", regex=True)
require("parent", "mNativeTextInputState = aState;",
        "Parent does not retain the pushed text-input snapshot")
require("parent", "mNativeTextInputState.mSequence = aState.mSequence;",
        "Parent does not advance the sequence watermark when geometry is unavailable")
require("parent", "TransformNativeTextInputReply(mNativeTextInputState, *offset);",
        "Cached geometry is not transformed into parent coordinates")
require("parent_h", "NativeTextInputReply mNativeTextInputState;",
        "Parent cache storage is missing")

# All BrowserParent additions must be class members, not declarations appended
# after the class by a zero-context patch. Also reject accidental duplicates.
parent_header = src["parent_h"]
class_start = parent_header.find("class BrowserParent final")
class_end = parent_header.find("\n};", class_start)
if class_start < 0 or class_end < 0:
    errors.append("BrowserParent class boundary could not be identified")
else:
    class_body = parent_header[class_start:class_end]
    for token, expected_count in (
        ("QueryNativeTextInput(", 1),
        ("NativeTextInputState() const", 1),
        ("RecvNativeTextInputPositionChanged()", 1),
        ("RecvNativeTextInputStateChanged(", 1),
        ("NativeTextInputOffset()", 1),
        ("TransformNativeTextInputReply(", 1),
        ("NativeTextInputReply mNativeTextInputState;", 1),
    ):
        if class_body.count(token) != expected_count:
            errors.append(
                f"BrowserParent class must contain exactly {expected_count} "
                f"occurrence(s) of {token!r}; found {class_body.count(token)}"
            )
        if parent_header.count(token) != expected_count:
            errors.append(
                f"BrowserParent header contains out-of-class or duplicate "
                f"occurrence(s) of {token!r}; found {parent_header.count(token)}"
            )

# Coalesce text/selection-driven native state snapshots at the end of the
# current content-process turn. Focus transitions remain immediate and cancel
# stale queued snapshots; dispatch failure must fall back to an immediate push.
require("puppet_h", "bool ScheduleNativeTextInputStateChanged();",
        "PuppetWidget does not declare the coalesced native state scheduler")
require("puppet_h", "void PublishNativeTextInputStateAfterSynchronousEdit();",
        "PuppetWidget does not expose a public synchronous-edit snapshot publisher")
require("puppet", "void PuppetWidget::PublishNativeTextInputStateAfterSynchronousEdit()",
        "PuppetWidget synchronous-edit snapshot publisher implementation is missing")
require("puppet", "if (mBrowserChild && GetInputContext().mIMEState.IsEditable()) {",
        "PuppetWidget edit-state publisher must only run for editable input")
require("puppet", "(void)NotifyNativeTextInputStateChanged(true);",
        "PuppetWidget synchronous-edit publisher must cancel the queued task and publish a fresh snapshot")
require("puppet", "if (mBrowserChild && GetInputContext().mIMEState.IsEditable()) {",
        "PuppetWidget edit-state publisher must only run for editable input")
require("puppet", "(void)NotifyNativeTextInputStateChanged(true);",
        "PuppetWidget synchronous-edit publisher must cancel the queued task and publish a fresh snapshot")
puppet_header = src["puppet_h"]
puppet_class_start = puppet_header.find("class PuppetWidget")
puppet_private = puppet_header.find("\n private:", puppet_class_start)
puppet_publish = puppet_header.find("PublishNativeTextInputStateAfterSynchronousEdit();", puppet_class_start)
if puppet_private < 0 or puppet_publish < 0 or puppet_publish > puppet_private:
    errors.append("PuppetWidget synchronous-edit publisher must be declared in the public section")
require("puppet_h", "mNativeTextInputStateUpdateGeneration = 0;",
        "PuppetWidget scheduler generation is not initialized")
require("puppet_h", "mNativeTextInputStateUpdatePending = false;",
        "PuppetWidget scheduler pending latch is not initialized")
require("puppet", "bool PuppetWidget::ScheduleNativeTextInputStateChanged()",
        "PuppetWidget coalesced state scheduler is missing")
require("puppet", "NS_DispatchToCurrentThread(NS_NewRunnableFunction(",
        "PuppetWidget state snapshot is not deferred to the current event loop")
require("puppet", "self->mNativeTextInputStateUpdateGeneration != generation",
        "Queued state snapshot is not invalidated by a newer focus generation")
require("puppet", "if (NS_FAILED(rv))",
        "State snapshot scheduling has no immediate fallback on dispatch failure")
if src["puppet"].count("if (!ScheduleNativeTextInputStateChanged()) {") != 2:
    errors.append("Text-change and selection-change notifications must share the coalesced state scheduler")
if src["puppet"].count("if (!NotifyNativeTextInputStateChanged(gotFocus)) {") != 1:
    errors.append("Focus transitions must keep their immediate native state update")
focus_state = re.search(
    r"bool PuppetWidget::NotifyNativeTextInputStateChanged\(bool aHasFocus,\s*bool aCompositionUpdate\) \{(?P<body>.*?)\n\}",
    src["puppet"], re.S
)
if not focus_state or not (
    focus_state.group("body").find("++mNativeTextInputStateUpdateGeneration") <
    focus_state.group("body").find("browserChild->NotifyNativeTextInputStateChanged(aHasFocus)")
):
    errors.append("Focus transitions must invalidate queued edit snapshots before publishing focus state")
scheduler = re.search(
    r"bool PuppetWidget::ScheduleNativeTextInputStateChanged\(\) \{(?P<body>.*?)\n\}",
    src["puppet"], re.S
)
if not scheduler:
    errors.append("Coalesced native state scheduler body could not be located")
else:
    body = scheduler.group("body")
    for token in ("mNativeTextInputStateUpdatePending", "NS_DispatchToCurrentThread",
                  "mNativeTextInputStateUpdateGeneration != generation",
                  "browserChild->NotifyNativeTextInputStateChanged(true)"):
        if token not in body:
            errors.append(f"Coalesced native state scheduler is missing {token!r}")

    # A valid queued task must release the pending latch before publishing.
    # Otherwise the first edit can permanently suppress all later snapshots.
    expected_publish = (
        "if (self->mNativeTextInputStateUpdateGeneration != generation) {\n"
        "          return;\n"
        "        }\n"
        "        self->mNativeTextInputStateUpdatePending = false;\n"
        "        RefPtr<BrowserChild> child = self->mBrowserChild;\n"
        "        if (child) {\n"
        "          child->NotifyNativeTextInputStateChanged(true);"
    )
    if expected_publish not in body:
        errors.append(
            "Queued native state task must pass generation validation, clear the pending latch, "
            "then publish the latest snapshot"
        )

# A queued snapshot must be invalidated when PuppetWidget teardown starts.
# The runnable retains the widget; without this generation bump it can still
# execute after Destroy() and potentially target a subsequently rebound actor.
destroy = re.search(
    r"void PuppetWidget::Destroy\(\) \{(?P<body>.*?)\n\}",
    src["puppet"], re.S
)
if not destroy:
    errors.append("PuppetWidget::Destroy could not be located")
else:
    destroy_body = destroy.group("body")
    generation_invalidate = destroy_body.find("++mNativeTextInputStateUpdateGeneration;")
    pending_reset = destroy_body.find("mNativeTextInputStateUpdatePending = false;")
    child_clear = destroy_body.find("mBrowserChild = nullptr;")
    if min(generation_invalidate, pending_reset, child_clear) < 0 or not (
        generation_invalidate < pending_reset < child_clear
    ):
        errors.append("PuppetWidget teardown must invalidate queued snapshots and clear the pending latch before releasing BrowserChild")

# Focus changes must discard the previous BrowserParent's cached snapshot.
# BrowserChild sequence counters are local to each content actor, so comparing
# sequence values across tabs can otherwise resurrect an older tab's state.
focus_invalidation = re.search(
    r"void TextInputHandler::InvalidateTextInputState\(bool aFocusChanged\) \{(?P<body>.*?)\n\}\n\nvoid TextInputHandler::InvalidateTextInputGeometry",
    src["editable"], re.S
)
if not focus_invalidation or "mNativeTextInputState.reset();" not in focus_invalidation.group("body"):
    errors.append("Focus changes must discard the previous BrowserParent's cached text-input snapshot")

if focus_invalidation and "mNativeTextInputStateBrowserTabId.reset();" not in focus_invalidation.group("body"):
    errors.append("Focus changes must release the weak owner of the cached BrowserParent snapshot")

# Sequence counters are actor-local. Verify that the previous snapshot is
# discarded when the exact BrowserParent owner changes, before comparing them.
require("handler_h", "Maybe<dom::TabId> mNativeTextInputStateBrowserTabId;",
        "Text-input snapshot cache does not retain a weak BrowserParent owner")
owner_match = re.search(
    r"const NativeTextInputReply\* TextInputHandler::LatestTextInputState\(\s*dom::BrowserParent& aBrowser\) \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
if not owner_match:
    errors.append("LatestTextInputState owner-validation function could not be located")
else:
    owner_body = owner_match.group("body")
    owner_lookup = owner_body.find("const dom::TabId browserTabId = aBrowser.GetTabId()")
    owner_reset = owner_body.find("mNativeTextInputState.reset();")
    owner_update = owner_body.find("mNativeTextInputStateBrowserTabId = Some(browserTabId)")
    sequence_compare = owner_body.find("pushed.mSequence <= mNativeTextInputState->mSequence")
    if min(owner_lookup, owner_reset, owner_update, sequence_compare) < 0 or not (owner_lookup < owner_reset < owner_update < sequence_compare):
        errors.append("BrowserParent identity must be checked and stale cache discarded before comparing actor-local sequence numbers")

    invalid_state_guard = owner_body.find("if (!pushed.mSucceeded || !pushed.mSelectable)")
    invalid_state_reset = owner_body.find("mNativeTextInputState.reset();", invalid_state_guard)
    if (invalid_state_guard < 0 or invalid_state_reset < 0 or
            not (sequence_compare < invalid_state_guard < invalid_state_reset)):
        errors.append("A newer unsuccessful or non-selectable pushed snapshot must invalidate the cached editable state")

# UIKit geometry should prefer the newest pushed snapshot and preserve a
# synchronous Gecko query fallback on cache misses.
require("editable", "cacheableQuery = geometryQuery || lineQuery",
        "Caret/selection/line queries are not marked cacheable")
require("editable", "LatestTextInputState(*browser)",
        "UIKit query path does not read the pushed snapshot")
require("editable", "if (!hasCachedReply)",
        "Cache-miss fallback is missing")
require("editable", "browser->QueryNativeTextInput(aRequest, aReply)",
        "Synchronous query fallback is missing")

# IME composition and committed-text callbacks must not synchronously rebuild
# UIKit selection views on every keystroke. They schedule the existing
# run-loop-coalesced geometry refresh instead.
for method, signature in (
    ("insertText", r"- \(void\)insertText:\(NSString\*\)aText \{"),
    ("markedText", r"- \(void\)setAttributedMarkedText:\(NSAttributedString\*\)aText"),
):
    match = re.search(signature + r"(?P<body>.*?)(?=\n\})", src["editable"], re.S)
    if not match:
        errors.append(f"{method} IME callback could not be located")
        continue
    body = match.group("body")
    if "[self selectionGeometryChanged];" not in body or "[self refreshSelectionUI];" in body:
        errors.append(f"{method} must use the coalesced selection-geometry refresh")
    if "handler->SynchronizeTextInputState(false, true, true);" not in body:
        errors.append(
            f"{method} must prefer a fresh pushed IME snapshot and fall back "
            "to a synchronous query only when no newer snapshot is available"
        )
require("editable", "if (!aFallbackToQuery)",
        "Pushed-state synchronization must retain its no-fresh-snapshot fallback")
require("editable", "aUsePushedState = false;",
        "Pushed-state synchronization must fall back to the synchronous query when stale")
require("editable", "mEditable.mPendingSelectionGeometryRefresh",
        "Coalesced selection refresh state is missing")
require("editable", "inModes:@[ NSRunLoopCommonModes ]",
        "Selection refresh is not deferred to the common run loop")

# Coalesced selection geometry refresh must release its pending latch before
# checking focus or refreshing UI. Otherwise a transient focus change can leave
# the latch stuck and suppress every later input/selection refresh.
geometry_refresh_start = src["editable"].find(
    "- (void)applySelectionGeometryChange {"
)
geometry_refresh_end = src["editable"].find("\n}", geometry_refresh_start) if geometry_refresh_start >= 0 else -1
if geometry_refresh_start < 0 or geometry_refresh_end < 0:
    errors.append("Coalesced selection geometry refresh implementation is missing")
else:
    geometry_refresh_body = src["editable"][geometry_refresh_start:geometry_refresh_end]
    latch_reset = geometry_refresh_body.find("mEditable.mPendingSelectionGeometryRefresh = NO;")
    focus_guard = geometry_refresh_body.find("if (![self isTextSelectable] || ![self isFirstResponder])")
    if latch_reset < 0 or focus_guard < 0 or latch_reset > focus_guard:
        errors.append("Selection geometry refresh must clear its pending latch before any early-return focus/selectability guard")

# NativeTextInputState is also read by refreshSelectionUI (caret color and
# activation). Keep the explicit prefetch only when UIKit's keyboard context
# update needs a synchronized snapshot; normal keystrokes must not read it twice.
expected_keyboard_prefetch = re.compile(
    r"if \(updateKeyboard\) \{\s*"
    r"if \(RefPtr<widget::TextInputHandler> handler = \[self textHandler\]\) \{\s*"
    r"handler->NativeTextInputState\(\);\s*\}\s*"
    r"UIKeyboardImpl\*"
)
if not geometry_refresh_body or not expected_keyboard_prefetch.search(geometry_refresh_body):
    errors.append("Selection geometry refresh must prefetch native text state only for keyboard-context updates")

# Keep UIKit text drag/drop state references aligned with the upstream state struct.
require("editable_h", "id<UIDropSession> mTextDropSession;",
        "GeckoEditableState text-drop session member is missing")
require("editable", "mEditable.mTextDropSession",
        "GeckoEditableSupport does not use the declared text-drop session member")
if "mEditable.mDropSession" in src["editable"]:
    errors.append("GeckoEditableSupport references nonexistent mDropSession instead of mTextDropSession")

# The editable support patch must call the exact setup/teardown selectors
# implemented by the upstream GeckoTextDragSupport category. A mismatch here
# compiles successfully but throws an unrecognized-selector exception during
# ChildView startup.
require("editable", "[self setupTextDragInteractions];",
        "ChildView startup does not call the implemented text-drag setup selector")
require("editable", "[self teardownTextDragInteractions];",
        "ChildView teardown does not call the implemented text-drag teardown selector")
require("text_drag", "@implementation ChildView (TextDrag)",
        "Upstream text-drag category implementation is missing")
require("text_drag", "- (void)setupTextDragInteractions {",
        "Implemented text-drag setup selector is missing")
require("text_drag", "- (void)teardownTextDragInteractions {",
        "Implemented text-drag teardown selector is missing")
for obsolete in ("setupDragDropInteractions", "teardownDragDropInteractions"):
    if obsolete in src["editable"]:
        errors.append(f"GeckoEditableSupport calls obsolete, unimplemented selector {obsolete}")

# The private GeckoEditableSupport patch declares and calls this selector
# from UIKit text-hit-testing paths. It must also provide a concrete method
# implementation; otherwise iOS keyboard/gesture callbacks crash with
# doesNotRecognizeSelector on ChildView. Coordinates must use the same
# UIKit-points -> device-pixels scale as nsWindow.mm touch dispatch.
geo_start = src["editable"].find(
    "- (mozilla::LayoutDeviceIntPoint)geckoPointForViewPoint:(CGPoint)aPoint {"
)
geo_end = src["editable"].find("\n}", geo_start) if geo_start >= 0 else -1
if geo_start < 0 or geo_end < 0:
    errors.append("ChildView geckoPointForViewPoint: is declared/called but has no implementation")
else:
    body = src["editable"][geo_start:geo_end]
    for token, message in (
        ("contentScaleFactor", "geckoPointForViewPoint must use the ChildView backing scale"),
        ("NSToIntRound", "geckoPointForViewPoint must use Gecko's native UIKit coordinate rounding"),
        ("LayoutDeviceIntPoint(NSToIntRound(aPoint.x * scale)", "geckoPointForViewPoint must return device-pixel coordinates"),
    ):
        if token not in body:
            errors.append(message)

# SelectionScrollTransform is built against the pinned Reynard 0.24.3 UIKit
# implementation. That ChildView does not implement contentTranslation;
# sending it from this function crashes during UIKit selection-rect updates.
selection_transform = re.search(
    r"gfx::Matrix TextInputHandler::SelectionScrollTransform\(.*?\n\}",
    src["editable"], re.S
)
if not selection_transform:
    errors.append("SelectionScrollTransform implementation could not be located")
elif re.search(r"\[\s*[A-Za-z_]\w*\s+contentTranslation\s*\]", selection_transform.group(0)):
    errors.append(
        "SelectionScrollTransform calls contentTranslation, which is not "
        "implemented by the pinned Reynard 0.24.3 ChildView"
    )

# UITextInteraction.inGesture is private and not guaranteed on every UIKit
# runtime. closestPositionToPoint: reaches this code while handling keyboard
# hit-tests, so never send the getter unless the runtime exposes it.
for interaction_name in (
    "mEditable.mEditableTextInteraction",
    "mEditable.mReadOnlyTextInteraction",
):
    in_gesture_guard = (
        rf"\[{re.escape(interaction_name)}\s+respondsToSelector:@selector\(inGesture\)\]"
        rf"\s*&&\s*{re.escape(interaction_name)}\.inGesture"
    )
    if not re.search(in_gesture_guard, src["editable"]):
        errors.append(
            f"{interaction_name} inGesture getter must be runtime-guarded"
        )

# UITextRangeAdjustmentInteraction.extentPoint is a private UIKit getter
# and may be absent on a runtime that still exposes hasActiveTouch. Guard the
# getter itself before reading the CGPoint property.
extent_point_guard = (
    r"\[adjustment respondsToSelector:@selector\(hasActiveTouch\)\]"
    r"\s*&&\s*adjustment\.hasActiveTouch"
    r"\s*&&\s*\[adjustment respondsToSelector:@selector\(extentPoint\)\]"
)
if not re.search(extent_point_guard, src["editable"]):
    errors.append("range-adjustment extentPoint getter must be runtime-guarded")

# UITextInteraction's assistantDelegate is private and varies by UIKit version.
# Both accessors must exist before attach/detach messages are sent.
assistant_delegate_guard = (
    "if ([interaction respondsToSelector:@selector(assistantDelegate)] &&\n"
    "      [interaction respondsToSelector:@selector(setAssistantDelegate:)]) {"
)
if src["editable"].count(assistant_delegate_guard) != 2:
    errors.append("UITextInteraction assistantDelegate getter/setter must be runtime-guarded in attach and detach")

# The interaction assistant's interactions and textSelectionView accessors
# are private UIKit selectors. interactionShouldBegin: reaches attachToInteractions;
# guard these getters so older UIKit variants cannot crash ChildView.
interaction_getter_guard = (
    "UITextInteraction* interaction = nil;\n"
    "  if ([mAssistant respondsToSelector:@selector(interactions)]) {\n"
    "    interaction = [mAssistant interactions];\n"
    "  }"
)
if src["editable"].count(interaction_getter_guard) != 2:
    errors.append("UIKit interaction assistant interactions getter must be guarded in attach and detach")

selection_view_getter_guard = (
    "static id TextSelectionViewForAssistant(\n"
    "    id<GeckoTextInteractionAssistant> aAssistant) {\n"
    "  return [aAssistant respondsToSelector:@selector(textSelectionView)]\n"
    "             ? [aAssistant textSelectionView]\n"
    "             : nil;\n"
    "}"
)
if selection_view_getter_guard not in src["editable"] or re.search(
    r"\[(?:assistant|\[self interactionAssistant\])\s+textSelectionView\]",
    src["editable"],
):
    errors.append("UIKit textSelectionView access must use the guarded compatibility helper")

# The assistant delegate must only forward an unknown selector to an assistant
# that actually implements it. Returning an arbitrary target can merely move
# doesNotRecognizeSelector to the target object.
forwarding_target_guard = (
    "- (id)forwardingTargetForSelector:(SEL)aSelector {\n"
    "  if ([mAssistant respondsToSelector:aSelector]) {\n"
    "    return mAssistant;\n"
    "  }\n"
    "  return [super forwardingTargetForSelector:aSelector];\n"
    "}"
)
if forwarding_target_guard not in src["editable"]:
    errors.append("UIKit assistant forwarding target must be checked before forwarding")

require("editable", "pushed.mSequence <= mNativeTextInputState->mSequence",
        "Stale snapshots are not rejected")
require("handler_h", "bool UsesPushedTextInputState();",
        "UIKit pushed-state mode declaration is missing")
require("native", "uint64_t mSequence = 0;",
        "Native text-input snapshot sequence field is missing")

# Preserve Reynard 0.24.3 iOS integration that shares the touched IPC files.
# These checks guard against a patch overlay silently dropping upstream
# declarations while retaining their out-of-line C++ definitions.
require("child_h", "void UpdateBackgroundColor(const nscolor& aColor);",
        "BrowserChild header is missing the UpdateBackgroundColor declaration")
require("child", "void BrowserChild::UpdateBackgroundColor(const nscolor& aColor)",
        "BrowserChild implementation of UpdateBackgroundColor is missing")
require("child", "SendUpdateBackgroundColor(aColor);",
        "BrowserChild does not send the background-color IPC message")
require("parent_h", "mozilla::ipc::IPCResult RecvUpdateBackgroundColor(const nscolor& aColor);",
        "BrowserParent header is missing the background-color IPC receiver declaration")
require("parent", "BrowserParent::RecvUpdateBackgroundColor(",
        "BrowserParent background-color IPC receiver implementation is missing")
require("parent_h", "void DispatchBackgroundColor();",
        "BrowserParent iOS background-color redispatch declaration is missing")
require("parent_h", "Maybe<nscolor> mBackgroundColor;",
        "BrowserParent iOS background-color cache is missing")
require("parent", 'include "mozilla/widget/BackgroundColor.h"',
        "BrowserParent iOS background-color integration include is missing")
require("ipdl", "async UpdateBackgroundColor(nscolor color);",
        "Background-color IPC contract is missing")

# Coalesce selection-scroll IPC with the already coalesced geometry refresh.
# Committed text and IME marked-text updates can arrive several times in one
# run-loop turn; only the latest caret position needs a scroll request.
insert_text_start = src["editable"].find("- (void)insertText:(NSString*)aText {")
insert_text_end = src["editable"].find("\n}", insert_text_start) if insert_text_start >= 0 else -1
marked_text_start = src["editable"].find("- (void)setAttributedMarkedText:(NSAttributedString*)aText")
marked_text_end = src["editable"].find("\n}", marked_text_start) if marked_text_start >= 0 else -1
pushed_start = src["editable"].find(
    "Maybe<NativeTextInputReply> TextInputHandler::NewerPushedTextInputState()"
)
pushed_end = src["editable"].find("\n}", pushed_start) if pushed_start >= 0 else -1
if pushed_start < 0 or pushed_end < 0:
    errors.append("Newer pushed text-input snapshot lookup could not be located")
else:
    pushed_body = src["editable"][pushed_start:pushed_end]
    missing_snapshot = pushed_body.find("if (!latest ||")
    empty_result = pushed_body.find("return Nothing();")
    valid_snapshot = pushed_body.find("return Some(*latest);")
    if min(missing_snapshot, empty_result, valid_snapshot) < 0 or not (missing_snapshot < empty_result < valid_snapshot):
        errors.append("Missing or stale pushed snapshots must trigger the synchronous query fallback")

for start, end, label in [(insert_text_start, insert_text_end, "committed text"), (marked_text_start, marked_text_end, "IME marked text")]:
    if start < 0 or end < 0:
        errors.append(f"{label} update method could not be located")
        continue
    body = src["editable"][start:end]
    if "[self scheduleSelectionScroll];" not in body or "[self scrollSelectionToVisible:NO];" in body:
        errors.append(f"{label} updates must defer and coalesce selection scrolling")
if "cancelPreviousPerformRequestsWithTarget:self" not in src["editable"] or "@selector(applyPendingSelectionScroll)" not in src["editable"]:
    errors.append("Selection scrolling must cancel stale same-turn requests before scheduling the latest caret scroll")

# Prefer the already-pushed IME snapshot after local text edits, but retain
# the synchronous query as a correctness fallback if the parent has not yet
# received a newer sequence.
require("handler_h",
        "bool SynchronizeTextInputState(bool aNotifyInputDelegate = false,\n                                 bool aUsePushedState = false,\n                                 bool aFallbackToQuery = false);",
        "TextInputHandler lacks the guarded pushed-state synchronization mode")
sync_start = src["editable"].find("bool TextInputHandler::SynchronizeTextInputState(")
sync_end = src["editable"].find("\n}", sync_start) if sync_start >= 0 else -1
if sync_start < 0 or sync_end < 0:
    errors.append("TextInputHandler synchronization implementation could not be located")
else:
    sync_body = src["editable"][sync_start:sync_end]
    pushed_lookup = sync_body.find("NewerPushedTextInputState()")
    fallback_guard = sync_body.find("if (!aFallbackToQuery)")
    fallback_switch = sync_body.find("aUsePushedState = false;")
    query_fallback = sync_body.find("QueryNativeTextInput(NativeTextInputRequest(), reply)")
    if min(pushed_lookup, fallback_guard, fallback_switch, query_fallback) < 0 or not (pushed_lookup < fallback_guard < fallback_switch < query_fallback):
        errors.append("Pushed-state synchronization must fall back to the synchronous query only when no newer snapshot exists")

for start, end, label in [(insert_text_start, insert_text_end, "committed text"), (marked_text_start, marked_text_end, "IME marked text")]:
    if start >= 0 and end >= 0:
        body = src["editable"][start:end]
        if "handler->SynchronizeTextInputState(false, true, true);" not in body:
            errors.append(f"{label} updates must prefer a newer pushed state with synchronous fallback")

# Dynamic-toolbar min-height is part of the 0.24.3 iOS baseline and must
# survive the Run 40 patch overlay in both IPC directions.
require("child_h", "const mozilla::ScreenIntCoord& aMinHeight);",
        "BrowserChild dynamic-toolbar receiver lacks the min-height argument")
require("child", "mDynamicToolbarMinHeight(0)",
        "BrowserChild dynamic-toolbar minimum-height field is not initialized")
require("child", "mDynamicToolbarMinHeight = aMinHeight;",
        "BrowserChild does not retain the dynamic-toolbar minimum height")
require("child_h", "ScreenIntCoord GetDynamicToolbarMinHeight() const",
        "BrowserChild dynamic-toolbar minimum-height accessor is missing")
require("parent", "widget->GetDynamicToolbarMinHeight()",
        "BrowserParent does not forward the dynamic-toolbar minimum height")
require("ipdl", "ScreenIntCoord minHeight);",
        "Dynamic-toolbar IPC contract lacks the minimum-height argument")

# Keyboard dismissal must target the currently focused Gecko widget. Keep the
# composition-finalization and blur ordering explicit: dismissing a software
# keyboard while an IME composition is active must not strand marked text.
dismiss_start = src["editable"].find("- (void)dismissSoftwareKeyboard {")
dismiss_end = src["editable"].find("\n}", dismiss_start) if dismiss_start >= 0 else -1
if dismiss_start < 0 or dismiss_end < 0:
    errors.append("ChildView dismissSoftwareKeyboard implementation is missing")
else:
    dismiss_body = src["editable"][dismiss_start:dismiss_end]
    unmark = dismiss_body.find("[self unmarkText];")
    blur = dismiss_body.find("request.mQuery = NativeTextInputQuery::BlurFocusedInput;")
    cancel = dismiss_body.find("[self cancelResponderBlur];")
    resign = dismiss_body.find("[self resignFirstResponder];")
    if min(unmark, blur, cancel, resign) < 0 or not (unmark < blur < cancel < resign):
        errors.append("Keyboard dismissal must finalize marked text, dispatch Gecko blur, cancel pending blur, then resign first responder")

keyboard_dismissal_start = src["editable"].find("- (void)keyboardDidRequestDismissal:(NSNotification*)aNotification {")
keyboard_dismissal_end = src["editable"].find("\n}", keyboard_dismissal_start) if keyboard_dismissal_start >= 0 else -1
if keyboard_dismissal_start < 0 or keyboard_dismissal_end < 0:
    errors.append("ChildView keyboardDidRequestDismissal implementation is missing")
else:
    dismissal_body = src["editable"][keyboard_dismissal_start:keyboard_dismissal_end]
    if "dom::BrowserParent::GetFocused()" not in dismissal_body or "browser->GetTextInputHandlingWidget()" not in dismissal_body:
        errors.append("Keyboard dismissal must resolve the focused BrowserParent widget")
    if "if ([self isEditable] && widget == mGeckoChild) {\n    mGeckoChild->DismissSoftwareKeyboard();" not in dismissal_body:
        errors.append("Keyboard dismissal must be restricted to the editable, currently focused Gecko widget")

# Resolve the actual focused descendant before querying its PresShell.
# The blur fast path operates on ContentEventHandler::mDocument, so this
# routing must continue to target an iframe's document rather than the top-level
# document when focus is inside a descendant browsing context.
recv_query_start = src["child"].find(
    "mozilla::ipc::IPCResult BrowserChild::RecvQueryNativeTextInput("
)
recv_query_end = src["child"].find("\n}", recv_query_start) if recv_query_start >= 0 else -1
if recv_query_start < 0 or recv_query_end < 0:
    errors.append("BrowserChild native text-input query receiver could not be located")
else:
    recv_query_body = src["child"][recv_query_start:recv_query_end]
    focused_descendant = recv_query_body.find("nsFocusManager::GetFocusedDescendant(")
    include_descendants = recv_query_body.find("nsFocusManager::eIncludeAllDescendants", focused_descendant)
    focused_document = recv_query_body.find("document = focusedWindow->GetDoc();", focused_descendant)
    pres_shell = recv_query_body.find("document ? document->GetPresShell() : nullptr;")
    if min(focused_descendant, include_descendants, focused_document, pres_shell) < 0 or not (focused_descendant < include_descendants < focused_document < pres_shell):
        errors.append("Native text-input queries must resolve the focused iframe document before obtaining its PresShell")

# Blur does not consume text selection or geometry. Dispatch it before
# InitCommon: that path flushes layout and resolves selection roots, neither of
# which is needed to clear the focused window.
blur_handler_start = src["content_event"].find("nsresult ContentEventHandler::QueryNativeTextInput(")
blur_handler_fast = src["content_event"].find("if (aRequest.mQuery == NativeTextInputQuery::BlurFocusedInput) {", blur_handler_start)
blur_handler_clear = src["content_event"].find("focusManager->ClearFocus(window);", blur_handler_fast)
blur_handler_success = src["content_event"].find("aReply.mSucceeded = true;", blur_handler_fast)
blur_handler_return = src["content_event"].find("return NS_OK;", blur_handler_fast)
blur_handler_init = src["content_event"].find("nsresult rv = InitCommon(eQuerySelectedText);", blur_handler_start)
if min(blur_handler_start, blur_handler_fast, blur_handler_clear, blur_handler_success, blur_handler_return, blur_handler_init) < 0 or not (blur_handler_start < blur_handler_fast < blur_handler_clear < blur_handler_success < blur_handler_return < blur_handler_init):
    errors.append("BlurFocusedInput must clear the focused window and return before selection initialization/layout flush")

# Blur does not consume geometry. Keep it off the widget-offset and
# coordinate-transform path while preserving the synchronous Gecko dispatch.
blur_fast_path = src["parent"].find("if (aRequest.mQuery == NativeTextInputQuery::BlurFocusedInput) {")
blur_send = src["parent"].find("return SendQueryNativeTextInput(aRequest, &aReply) && aReply.mSucceeded;", blur_fast_path)
offset_lookup = src["parent"].find("const Maybe<LayoutDeviceIntPoint> offset = NativeTextInputOffset();")
if blur_fast_path < 0 or blur_send < blur_fast_path or offset_lookup < 0 or blur_send > offset_lookup:
    errors.append("BlurFocusedInput must bypass unused widget-offset and geometry transforms")

# IPC contracts and editing correctness.
for token, message in [
    ("async NativeTextInputStateChanged(NativeTextInputReply state)", "State updates are not asynchronous"),
    ("sync NativeKeyEvent(", "Synchronous key reply IPC is missing"),
    ("sync NativeCompositionEvent(", "Composition IPC is missing"),
    ("sync QueryNativeTextInput(", "Text-input query IPC is missing"),
    ("sync NativeSelectionEvent(", "Selection reply IPC is missing"),
]:
    require("ipdl", token, message)
require("puppet", "NotifyNativeTextInputStateChanged",
        "PuppetWidget does not notify BrowserChild about IME state")
require("child_h", "void NotifyNativeTextInputStateChanged(bool aHasFocus);",
        "BrowserChild IME notification declaration is missing")

# Position-only changes use the existing geometry notification rather than
# rebuilding and pushing the complete text/selection snapshot.
position_start = src["child"].find(
    "void BrowserChild::NotifyNativeTextInputPositionChanged()"
)
position_end = src["child"].find("\n}", position_start) if position_start >= 0 else -1
if position_start < 0 or position_end < 0:
    errors.append("BrowserChild position-only notification method is missing")
else:
    position_body = src["child"][position_start:position_end]
    if "SendNativeTextInputPositionChanged();" not in position_body:
        errors.append("Position-only notification must use the existing position IPC")
    if "IsEditable()" in position_body:
        errors.append("Position-only notification must also be available for editable inputs")

puppet_position_start = src["puppet"].find(
    "nsresult PuppetWidget::NotifyIMEOfPositionChange("
)
puppet_position_end = src["puppet"].find("\n}", puppet_position_start) if puppet_position_start >= 0 else -1
if puppet_position_start < 0 or puppet_position_end < 0:
    errors.append("PuppetWidget position-change handler could not be located")
else:
    position_body = src["puppet"][puppet_position_start:puppet_position_end]
    if "NotifyNativeTextInputPositionChanged()" not in position_body:
        errors.append("Position changes must use the geometry-only notification path")
    if "NotifyNativeTextInputStateChanged(true)" in position_body:
        errors.append("Position changes must not push a full text-input snapshot")

pushed_branch_start = src["editable"].find(
    "if (UsesPushedTextInputState() && !mSynchronizingNativeTextInputState &&\n"
    "      mNativeTextInputStateDirty) {"
)
if pushed_branch_start < 0:
    errors.append(
        "Pushed-state path must gate full synchronization on dirty text state "
        "and leave dirty geometry for the Appearance-only refresh"
    )
else:
    pushed_branch_end = src["editable"].find("\n  }", pushed_branch_start)
    if pushed_branch_end < 0:
        errors.append("Pushed-state synchronization block is unterminated")
    else:
        pushed_body = src["editable"][pushed_branch_start:pushed_branch_end]
        if "SynchronizeTextInputState(true, true)" not in pushed_body:
            errors.append("Dirty pushed text state must synchronize before geometry refresh")
        # A failed text-state synchronization must stop: geometry offsets are
        # only valid against a synchronized text/selection snapshot. On success,
        # execution must continue into the Appearance-only geometry refresh.
        failure_guard = (
            "if (!SynchronizeTextInputState(true, true)) {\n"
            "      return nullptr;\n"
            "    }"
        )
        if failure_guard not in pushed_body:
            errors.append("Failed pushed-state synchronization must stop before geometry refresh")
        else:
            outside_guard = pushed_body.replace(failure_guard, "", 1)
            if "return " in outside_guard:
                errors.append("Successful pushed-state synchronization must continue to geometry refresh")

# Input-driven scroll requests must be trailing-edge debounced. A zero-delay
# selector only coalesces within one run-loop turn and still issues a query for
# nearly every keyboard event during sustained typing.
selection_scroll = re.search(
    r"- \(void\)scheduleSelectionScroll \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
if (not selection_scroll or
        "cancelPreviousPerformRequestsWithTarget:self" not in selection_scroll.group("body") or
        "afterDelay:0.15" not in selection_scroll.group("body")):
    errors.append("Input-driven selection scrolling must use a 150ms trailing-edge debounce")

# Ordinary backward deletion is dispatched through synchronous native edit IPC,
# whose receiver publishes a fresh nested snapshot before returning. Consume that
# snapshot here and coalesce caret scrolling just like committed text insertion.
delete_start = src["editable"].find("- (void)deleteBackward {")
delete_end = src["editable"].find("\n}", delete_start) if delete_start >= 0 else -1
if delete_start < 0 or delete_end < 0:
    errors.append("ChildView deleteBackward implementation is missing")
else:
    delete_body = src["editable"][delete_start:delete_end]
    delete_sync = "handler->SynchronizeTextInputState(false, true, true);"
    if delete_sync not in delete_body:
        errors.append("Ordinary backward deletion must prefer the post-edit pushed snapshot and retain synchronous fallback")
    if "[self scheduleSelectionScroll];" not in delete_body or "[self selectionGeometryChanged];" not in delete_body:
        errors.append("Backward deletion must coalesce caret scrolling and use the geometry refresh path")
    if "[self scrollSelectionToVisible:NO];" in delete_body:
        errors.append("Backward deletion must not force an immediate selection-scroll query")
 
# On iOS 16+, updateEditMenu returns immediately during normal focused editing.
# Keep the cleanup call for blur/drag states, but skip resolving the interaction
# assistant on every coalesced caret refresh in the common typing state.
selection_refresh = re.search(
    r"- \(void\)refreshSelectionUI \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
expected_menu_guard = """if (@available(iOS 16.0, *)) {
    if (![self isFirstResponder] || mEditable.mTextDragSession ||
        mEditable.mTextDropSession) {
      [self updateEditMenu];
    }
  } else {
    if (![self isFirstResponder] || mEditable.mTextDragSession ||
        mEditable.mTextDropSession ||
        (mEditable.mShowingTextStyleOptions && ![self hasSelection])) {
      [self updateEditMenu];
    }
  }"""
if not selection_refresh or expected_menu_guard not in selection_refresh.group("body"):
    errors.append("Selection refresh must skip the iOS 16+ edit-menu no-op while preserving blur/drag cleanup")

# On iOS 15, updateEditMenu is also a no-op during ordinary focused typing
# unless text-style options are active without a selection. Preserve cleanup
# for blur and drag/drop, but avoid the method call in the common case.
expected_ios15_menu_guard = re.compile(
    r"if \(!\[self isFirstResponder\] \|\| mEditable\.mTextDragSession \|\|"
    r"\s*mEditable\.mTextDropSession \|\|"
    r"\s*\(mEditable\.mShowingTextStyleOptions && !\[self hasSelection\]\)\)"
    r"\s*\{\s*\[self updateEditMenu\];\s*\}"
)
if not selection_refresh or not expected_ios15_menu_guard.search(selection_refresh.group("body")):
    errors.append("Selection refresh must skip the iOS 15 edit-menu no-op while preserving blur/drag/style cleanup")



# Opt-in diagnostics measure pushed-state fallback and content-side snapshots.
# With the NativeTextInput log module disabled, per-edit paths do not read a
# clock or update counters.
require("editable", '#include "mozilla/Logging.h"', "Native text-input diagnostics lack Gecko logging declarations")
require("editable", '#include "mozilla/TimeStamp.h"', "Native text-input diagnostics lack monotonic timing declarations")
require("editable", 'static LazyLogModule sNativeTextInputLog("NativeTextInput");',
        "Native text-input diagnostics log module is missing")
require("child", '#include "mozilla/Logging.h"', "Content snapshot diagnostics lack Gecko logging declarations")
require("child", '#include "mozilla/TimeStamp.h"', "Content snapshot diagnostics lack monotonic timing declarations")
child_snapshot = re.search(
    r"void BrowserChild::NotifyNativeTextInputStateChanged\(bool aHasFocus,\s*bool aCompositionUpdate\) \{(?P<body>.*?)\n\}",
    src["child"], re.S
)
if not child_snapshot:
    errors.append("Content snapshot diagnostic session method could not be located")
else:
    body = child_snapshot.group("body")
    for token in ("MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info)",
                  "measureSnapshot ? TimeStamp::Now() : TimeStamp()",
                  "if (measureSnapshot)", "mNativeTextInputSnapshotCount = 0;",
                  "mNativeTextInputSnapshotFailureCount = 0;",
                  "snapshot-session sequence="):
        if token not in body:
            errors.append(f"Content snapshot diagnostics are missing {token!r}")
    if body.find("if (!aHasFocus)") > body.find("mNativeTextInputSnapshotCount = 0;"):
        errors.append("Snapshot counters must reset on focus loss")
    if any(token in body for token in ("mText", "aText", "mURL")):
        errors.append("Snapshot diagnostics must not log text, URL, or user content")
    # Bind the opt-in check to the actual initializer. Merely finding a
    # MOZ_LOG_TEST elsewhere in the method is insufficient: a regression such
    # as "const bool measureSnapshot = true" would otherwise pass.
    snapshot_gate = re.search(
        r"const bool measureSnapshot\s*=\s*"
        r"MOZ_LOG_TEST\(sNativeTextInputLog,\s*LogLevel::Info\);",
        body,
    )
    if not snapshot_gate:
        errors.append("Snapshot timing must be directly gated by the NativeTextInput log level")
    if len(re.findall(r"\bconst bool measureSnapshot\s*=", body)) != 1:
        errors.append("Snapshot timing must have exactly one explicit opt-in gate")
    snapshot_timer = re.search(
        r"const TimeStamp snapshotStart\s*=\s*"
        r"measureSnapshot\s*\?\s*TimeStamp::Now\(\)\s*"
        r":\s*TimeStamp\(\);",
        body,
    )
    if "TimeStamp::Now()" in body and not snapshot_timer:
        errors.append("Snapshot clock reads must remain conditional on the opt-in gate")

fallback_sync = re.search(
    r"bool TextInputHandler::SynchronizeTextInputState\(.*?\) \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
if not fallback_sync:
    errors.append("UIKit synchronous fallback diagnostic method could not be located")
else:
    body = fallback_sync.group("body")
    for token in ("usedPushedStateFallback = true;",
                  "if (measureFallback)",
                  "mNativeTextInputFallbackCount",
                  "mNativeTextInputFallbackFailureCount"):
        if token not in body:
            errors.append(f"Synchronous fallback diagnostics are missing {token!r}")
    # The fallback counter must be tied to BOTH a real cache miss and the
    # explicit log-level opt-in, not merely contain those tokens separately.
    fallback_gate = re.search(
        r"const bool measureFallback\s*=\s*"
        r"usedPushedStateFallback\s*&&\s*"
        r"MOZ_LOG_TEST\(sNativeTextInputLog,\s*LogLevel::Info\);",
        body,
    )
    if not fallback_gate:
        errors.append("Fallback timing must be directly gated by a pushed-state miss and log-level opt-in")
    if len(re.findall(r"\bconst bool measureFallback\s*=", body)) != 1:
        errors.append("Fallback timing must have exactly one explicit opt-in gate")
    fallback_timer = re.search(
        r"const TimeStamp fallbackStart\s*=\s*"
        r"measureFallback\s*\?\s*TimeStamp::Now\(\)\s*"
        r":\s*TimeStamp\(\);",
        body,
    )
    if "TimeStamp::Now()" in body and not fallback_timer:
        errors.append("Fallback clock reads must remain conditional on the opt-in gate")

fallback_session = re.search(
    r"void TextInputHandler::InvalidateTextInputState\(bool aFocusChanged\) \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
if not fallback_session:
    errors.append("UIKit fallback session boundary could not be located")
else:
    body = fallback_session.group("body")
    for token in ("fallback-session focus_generation=",
                  "mNativeTextInputFallbackCount = 0;",
                  "mNativeTextInputFallbackFailureCount = 0;",
                  "mNativeTextInputFallbackTotalUs = 0.0;",
                  "mNativeTextInputFallbackMaxUs = 0.0;"):
        if token not in body:
            errors.append(f"Fallback session summary/reset is missing {token!r}")
    if body.find("if (aFocusChanged)") < 0 or body.find("mNativeTextInputFallbackCount = 0;") < body.find("if (aFocusChanged)"):
        errors.append("Fallback counters must reset only at a focus-generation boundary")

# Per-session edit counts let the fallback/query totals be interpreted against
# the actual native editing workload, without logging any entered content.
edit_recorder = re.search(
    r"void TextInputHandler::RecordNativeTextInputEdit\(.*?\) \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
if not edit_recorder:
    errors.append("Native text-input edit recorder could not be located")
else:
    body = edit_recorder.group("body")
    if "if (!MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info))" not in body:
        errors.append("Native text-input edit counters must remain opt-in")
    for token in (
        "NativeTextInputEditType::CommittedText",
        "++mNativeTextInputCommittedEditCount;",
        "NativeTextInputEditType::MarkedText",
        "++mNativeTextInputMarkedEditCount;",
        "NativeTextInputEditType::BackwardDelete",
        "++mNativeTextInputBackwardDeleteCount;",
    ):
        if token not in body:
            errors.append(f"Native edit recorder is missing {token!r}")

for signature, kind, label in (
    (r"- \(void\)insertText:\(NSString\*\)aText \{(?P<body>.*?)\n\}", "CommittedText", "committed text"),
    (r"- \(void\)setAttributedMarkedText:\(NSAttributedString\*\)aText.*?\{(?P<body>.*?)\n\}", "MarkedText", "marked text"),
    (r"- \(void\)deleteBackward \{(?P<body>.*?)\n\}", "BackwardDelete", "backward delete"),
):
    match = re.search(signature, src["editable"], re.S)
    if not match or f"NativeTextInputEditType::{kind}" not in match.group("body"):
        errors.append(f"{label} edits must be counted in their native input path")

fallback_session = re.search(
    r"void TextInputHandler::InvalidateTextInputState\(bool aFocusChanged\) \{(?P<body>.*?)\n\}",
    src["editable"], re.S
)
if fallback_session:
    body = fallback_session.group("body")
    for token in (
        "edits_committed=%llu",
        "edits_marked=%llu",
        "edits_delete=%llu",
        "mNativeTextInputCommittedEditCount = 0;",
        "mNativeTextInputMarkedEditCount = 0;",
        "mNativeTextInputBackwardDeleteCount = 0;",
    ):
        if token not in body:
            errors.append(f"Native edit session summary/reset is missing {token!r}")

require("handler_h", "mNativeTextInputCommittedEditCount = 0;",
        "Committed-text diagnostic counter is not initialized")
require("handler_h", "mNativeTextInputMarkedEditCount = 0;",
        "Marked-text diagnostic counter is not initialized")
require("handler_h", "mNativeTextInputBackwardDeleteCount = 0;",
        "Backward-delete diagnostic counter is not initialized")

require("handler_h", "mNativeTextInputFallbackCount = 0;",
        "UIKit fallback diagnostic counters are not initialized")
require("child_h", "mNativeTextInputSnapshotCount = 0;",
        "Content snapshot diagnostic counters are not initialized")

# Inspect only the two aggregate log calls for privacy-sensitive fields. The
# surrounding synchronization function legitimately reads and compares text.
for log_marker in ("snapshot-session sequence=", "fallback-session focus_generation="):
    marker_at = src["child"].find(log_marker)
    source = src["child"]
    if marker_at < 0:
        source = src["editable"]
        marker_at = source.find(log_marker)
    if marker_at >= 0:
        log_start = source.rfind("MOZ_LOG(", 0, marker_at)
        log_end = source.find("));", marker_at)
        log_body = source[log_start:log_end if log_end >= 0 else len(source)]
        if any(token in log_body for token in ("mText", "aText", "mURL", "mSelection")):
            errors.append(f"{log_marker} must not include text, URL, or selection data")


# State-snapshot InitCommon timing isolates the content-side initialization
# cost (including its pending-layout flush) without logging per-edit details.
native_query = re.search(
    r"nsresult ContentEventHandler::QueryNativeTextInput\(.*?\) \{(?P<body>.*?)\n\}",
    src["content_event"], re.S
)
if not native_query:
    errors.append("Native text-input ContentEventHandler query could not be located")
else:
    body = native_query.group("body")
    for token in (
        "aRequest.mQuery == NativeTextInputQuery::State",
        "aRequest.mQuery == NativeTextInputQuery::CompositionState",
        "MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info)",
        "measureInitCommon ? TimeStamp::Now() : TimeStamp()",
        "if (measureInitCommon)",
        "if (mDocument)",
        "RecordNativeTextInputInitCommonDuration(durationUs)",
    ):
        if token not in body:
            errors.append(f"State-snapshot InitCommon timing is missing {token!r}")

init_recorder = re.search(
    r"void BrowserChild::RecordNativeTextInputInitCommonDuration\(.*?\) \{(?P<body>.*?)\n\}",
    src["child"], re.S
)
if not init_recorder:
    errors.append("BrowserChild InitCommon duration recorder could not be located")
else:
    body = init_recorder.group("body")
    if "if (!MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info))" not in body:
        errors.append("InitCommon duration counters must remain opt-in")
    for token in (
        "++mNativeTextInputInitCommonCount;",
        "mNativeTextInputInitCommonTotalUs += aDurationUs;",
        "mNativeTextInputInitCommonMaxUs = aDurationUs;",
    ):
        if token not in body:
            errors.append(f"InitCommon duration recorder is missing {token!r}")

require("child_h", "mNativeTextInputInitCommonCount = 0;",
        "InitCommon duration counter is not initialized")
require("child_h", "mNativeTextInputInitCommonTotalUs = 0.0;",
        "InitCommon total duration is not initialized")
require("child_h", "mNativeTextInputInitCommonMaxUs = 0.0;",
        "InitCommon maximum duration is not initialized")

snapshot_session = re.search(
    r"void BrowserChild::NotifyNativeTextInputStateChanged\(bool aHasFocus,\s*bool aCompositionUpdate\) \{(?P<body>.*?)\n\}",
    src["child"], re.S
)
if not snapshot_session:
    errors.append("Content snapshot session boundary could not be located")
else:
    body = snapshot_session.group("body")
    for token in (
        "init_count=%llu",
        "init_total_us=%.1f",
        "init_max_us=%.1f",
        "mNativeTextInputInitCommonCount = 0;",
        "mNativeTextInputInitCommonTotalUs = 0.0;",
        "mNativeTextInputInitCommonMaxUs = 0.0;",
    ):
        if token not in body:
            errors.append(f"Snapshot session InitCommon summary/reset is missing {token!r}")


# Composition changes carry fresh text/selection while reusing valid editor geometry.
require("native", "CompositionState,", "NativeTextInputQuery lacks the composition-only state kind")
require("native", "bool mGeometryIncluded = false;",
        "NativeTextInputReply does not distinguish partial geometry snapshots")
require("native_ipc", "mSelectable, mGeometryIncluded, mHasText",
        "NativeTextInputReply geometry flag is not serialized over IPC")
require("native_ipc", "NativeTextInputQuery::CompositionState> {};",
        "CompositionState enum value is outside the IPC serializer range")
require("child", "NativeTextInputQuery::CompositionState",
        "BrowserChild does not select the lightweight composition query")
require("child", "bool aCompositionUpdate",
        "BrowserChild state publisher does not accept composition-update mode")
require("puppet", "bool aCompositionUpdate",
        "PuppetWidget state publisher does not propagate composition-update mode")
require("puppet", "NotifyNativeTextInputStateChanged(true, aCompositionUpdate)",
        "Synchronous state publisher does not propagate composition-update mode")
require("puppet_h", "bool aCompositionUpdate = false",
        "PuppetWidget composition-update mode lacks a safe default")
require("editable", "if (!reply.mGeometryIncluded)",
        "TextInputHandler does not detect partial composition snapshots")
require("editable", "mNativeTextInputState && mNativeTextInputState->mGeometryIncluded",
        "Composition merge must require a complete cached geometry snapshot")
require("editable", "mNativeTextInputState && !mNativeTextInputGeometryDirty",
        "Composition snapshot merge does not require valid cached geometry")
require("editable", "reply.mRect = cached.mRect;",
        "Composition snapshot merge does not preserve editor bounds")
require("editable", "reply.mSelectionScrollers = cached.mSelectionScrollers;",
        "Composition snapshot merge does not preserve scroll references")
require("editable", "QueryNativeTextInput(NativeTextInputRequest(), fullReply)",
        "Cold or invalidated geometry does not fall back to a full snapshot")
require("editable", "appearance.mQuery = NativeTextInputQuery::Appearance;",
        "Invalidated cached geometry does not use the cheaper Appearance query")
require("editable", "QueryNativeTextInput(appearance, geometryReply)",
        "Invalidated cached geometry Appearance query is missing")
require("editable", "reply.mRect = geometryReply.mRect;",
        "Appearance refresh does not merge the updated editor bounds")
require("editable", "if (!mNativeTextInputGeometryDirty ||\n          mWidget->IsAsyncScrolling(mNativeTextInputState->mSelectionScrollers))",
        "Composition merge must not force geometry refresh during async scrolling")
require("editable", "mNativeTextInputGeometryDirty = keepGeometryDirty;",
        "Composition merge must preserve invalidation during async scrolling")
require("editable", "reply.mGeometryIncluded = true;",
        "Composition snapshot merge does not mark the merged cache complete")
require("content_event", "case NativeTextInputQuery::CompositionState:",
        "ContentEventHandler does not handle lightweight composition state")
require("content_event", "if (aRequest.mQuery == NativeTextInputQuery::State) {\n        WidgetQueryContentEvent editor",
        "Composition state query still recomputes editor geometry")
require("content_event", "aReply.mGeometryIncluded = true;",
        "Full State/Appearance queries do not mark geometry as included")
composition_handler = re.search(
    r"mozilla::ipc::IPCResult BrowserChild::RecvNativeCompositionEvent\([^)]*\) \{(?P<body>.*?)\n\}",
    src["child"], re.S
)
if not composition_handler or "aEvent.mMessage == eCompositionChange" not in composition_handler.group("body"):
    errors.append("Only composition-change events should use lightweight snapshots")

if errors:
    print("GPT input latency source validation FAILED:")
    for error in errors:
        print(" - " + error)
    raise SystemExit(1)
print("GPT input latency source invariants passed.")
