#!/usr/bin/env python3
"""Mutation tests proving the GPT input source validator rejects regressions."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

repo = Path(__file__).resolve().parents[1]
source_root = Path(sys.argv[1]).resolve()
validator = repo / "tools/validate-gpt-input-latency.py"
relative = [
    "dom/ipc/BrowserChild.cpp",
    "dom/ipc/BrowserChild.h",
    "dom/ipc/BrowserParent.cpp",
    "dom/ipc/BrowserParent.h",
    "dom/ipc/PBrowser.ipdl",
    "widget/PuppetWidget.cpp",
    "widget/PuppetWidget.h",
    "widget/uikit/TextInputHandler.h",
    "widget/uikit/GeckoEditableSupport.mm",
    "widget/uikit/GeckoEditableSupport.h",
    "widget/uikit/GeckoTextDragSupport.mm",
    "widget/NativeTextInput.h",
    "dom/events/ContentEventHandler.cpp",
]

def run(root):
    return subprocess.run(
        [sys.executable, str(validator), str(root)],
        text=True, capture_output=True
    )

def mutate_case(temp, rel, old, new, label):
    target = temp / "engine/firefox" / rel
    data = target.read_text()
    count = data.count(old)
    expected_count = {
        # Committed text, marked text, and ordinary backward deletion all
        # schedule the same coalesced caret-scroll path.
        "text input scroll request coalescing": 3,
        "post-edit pushed-state synchronization": 3,
        "UIKit text-drop state member contract": 2,
        "text and selection state updates must use the coalesced scheduler": 2,
    }.get(label, 1)
    if count != expected_count:
        raise SystemExit(
            f"Mutation test setup failed for {label}: "
            f"expected {expected_count} target(s), found {count}"
        )
    target.write_text(data.replace(old, new, expected_count))
    result = run(temp)
    if result.returncode == 0:
        raise SystemExit(f"Validator failed to detect regression: {label}")
    print(f"Mutation correctly rejected: {label}")

with tempfile.TemporaryDirectory(prefix="gpt-input-validator-") as tmp:
    temp = Path(tmp)
    for rel in relative:
        dest = temp / "engine/firefox" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_root / "engine/firefox" / rel, dest)

    baseline = run(temp)
    if baseline.returncode:
        raise SystemExit("Unmodified source fixture did not pass:\n" + baseline.stdout + baseline.stderr)
    print("Unmodified source fixture passed.")

    cases = [
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (!MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info)) {",
         "if (true) {",
         "native edit counters must remain opt-in"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "TextInputHandler::NativeTextInputEditType::CommittedText);",
         "TextInputHandler::NativeTextInputEditType::MarkedText);",
         "committed-text edits must be counted distinctly"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "mNativeTextInputCommittedEditCount = 0;",
         "mNativeTextInputCommittedEditCount = 1;",
         "native edit counters must reset at focus change"),
        ("dom/ipc/BrowserChild.cpp",
         "const bool measureSnapshot =\n        MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info);",
         "const bool measureSnapshot = true;",
         "snapshot timing must remain opt-in"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "usedPushedStateFallback &&\n      MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info)",
         "usedPushedStateFallback",
         "fallback timing must remain opt-in"),
        ("dom/ipc/BrowserChild.cpp",
         "mNativeTextInputSnapshotCount = 0;",
         "mNativeTextInputSnapshotCount = 1;",
         "snapshot counters must reset at focus loss"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "mNativeTextInputFallbackCount = 0;",
         "mNativeTextInputFallbackCount = 1;",
         "fallback counters must reset at focus change"),
        # Protect the post-edit pushed-state fast path for ordinary Backspace.
        ("dom/ipc/BrowserParent.cpp",
         "if (aState.mSequence <= mNativeTextInputState.mSequence) {",
         "if (false) {",
         "parent must reject stale and duplicate native text-input snapshots"),
        ("dom/ipc/BrowserParent.cpp",
         "mNativeTextInputState.mSequence = aState.mSequence;",
         "mNativeTextInputState.mSequence = 0;",
         "parent must preserve a sequence watermark when geometry is unavailable"),
        ("dom/ipc/BrowserParent.cpp",
         "mNativeTextInputState = NativeTextInputReply();",
         "mNativeTextInputState = aState;",
         "parent must clear invalid geometry snapshots before advancing the watermark"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (!pushed.mSucceeded || !pushed.mSelectable) {",
         "if (false) {",
         "UIKit must reject unsuccessful pushed snapshots and fall back safely"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::BackwardDelete);\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::BackwardDelete);\n    handler->SynchronizeTextInputState();\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "backward deletion must consume the post-edit pushed snapshot and coalesce caret scrolling"),
        ("widget/PuppetWidget.cpp",
         "if (mBrowserChild && GetInputContext().mIMEState.IsEditable()) {",
         "if (GetInputContext().mIMEState.IsEditable()) {",
         "post-sync-edit publisher must guard the BrowserChild lifetime"),
        ("widget/PuppetWidget.cpp",
         "self->mNativeTextInputStateUpdateGeneration != generation",
         "self->mNativeTextInputStateUpdatePending",
         "queued native state generation guard"),
        ("widget/PuppetWidget.cpp",
         "if (!ScheduleNativeTextInputStateChanged()) {",
         "if (!NotifyNativeTextInputStateChanged(true)) {",
         "text and selection state updates must use the coalesced scheduler"),
        ("widget/PuppetWidget.cpp",
         "++mNativeTextInputStateUpdateGeneration;\n  mNativeTextInputStateUpdatePending = false;\n#endif\n  Base::OnDestroy();",
         "++mNativeTextInputStateUpdateGeneration;\n  mNativeTextInputStateUpdatePending = true;\n#endif\n  Base::OnDestroy();",
         "queued native text snapshot teardown invalidation"),
        ("widget/PuppetWidget.cpp",
         "self->mNativeTextInputStateUpdatePending = false;\n        RefPtr<BrowserChild> child = self->mBrowserChild;",
         "self->mNativeTextInputStateUpdatePending = true;\n        RefPtr<BrowserChild> child = self->mBrowserChild;",
         "queued native snapshot must release pending latch before publish"),

        ("dom/ipc/BrowserChild.h",
         "void UpdateBackgroundColor(const nscolor& aColor);",
         "void UpdateBackgroundColor_REMOVED(const nscolor& aColor);",
         "BrowserChild background-color declaration"),
        ("dom/ipc/PBrowser.ipdl",
         "async UpdateBackgroundColor(nscolor color);",
         "async UpdateBackgroundColor_REMOVED(nscolor color);",
         "background-color IPC contract"),
        ("dom/ipc/PBrowser.ipdl",
         "ScreenIntCoord minHeight);",
         "ScreenIntCoord removedMinHeight);",
         "dynamic-toolbar minimum-height IPC contract"),
        ("dom/ipc/BrowserParent.cpp",
         "if (aRequest.mQuery == NativeTextInputQuery::BlurFocusedInput) {\n    return SendQueryNativeTextInput(aRequest, &aReply) && aReply.mSucceeded;\n  }",
         "if (false) {\n    return SendQueryNativeTextInput(aRequest, &aReply) && aReply.mSucceeded;\n  }",
         "blur query geometry fast path"),
        ("dom/events/ContentEventHandler.cpp",
         "focusManager->ClearFocus(window);\n    aReply.mSucceeded = true;\n    return NS_OK;",
         "focusManager->ClearFocus(window);\n    aReply.mSucceeded = true;\n    return NS_ERROR_FAILURE;",
         "blur query must complete before selection initialization"),
        ("dom/ipc/BrowserChild.cpp",
         "nsFocusManager::eIncludeAllDescendants",
         "nsFocusManager::eIncludeOnlyChromeDescendants",
         "blur must resolve the focused iframe document"),
        ("dom/ipc/BrowserParent.cpp",
         "const bool waitingForReply = aEvent.IsWaitingReplyFromRemoteProcess();",
         "const bool waitingForReply_REMOVED = aEvent.IsWaitingReplyFromRemoteProcess();",
         "synchronous-key-event gating"),
        ("dom/ipc/BrowserChild.cpp",
         "mozilla::ipc::IPCResult BrowserChild::RecvNativeInsertText(\n    const nsAString& aStringToInsert) {\n  mozilla::ipc::IPCResult rv = RecvInsertText(aStringToInsert);\n  if (mPuppetWidget) {\n    mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit();\n  }\n  return rv;\n}",
         "mozilla::ipc::IPCResult BrowserChild::RecvNativeInsertText(\n    const nsAString& aStringToInsert) {\n  mozilla::ipc::IPCResult rv = RecvInsertText(aStringToInsert);\n  return rv;\n}",
         "native insert IPC must publish nested state before its synchronous reply"),
        ("widget/PuppetWidget.h",
         "void PublishNativeTextInputStateAfterSynchronousEdit();",
         "void PublishNativeTextInputStateAfterSynchronousEdit_REMOVED();",
         "post-sync-edit publisher must remain publicly accessible"),
        ("widget/PuppetWidget.cpp",
         "(void)NotifyNativeTextInputStateChanged(true);",
         "(void)NotifyNativeTextInputStateChanged(false);",
         "post-sync-edit wrapper must publish a focused snapshot"),
        ("dom/ipc/PBrowser.ipdl",
         "[Nested=inside_cpow] async NativeTextInputStateChanged(NativeTextInputReply state);",
         "async NativeTextInputStateChanged(NativeTextInputReply state);",
         "native text-input state must remain nestable inside synchronous edits"),
        ("dom/ipc/PBrowser.ipdl",
         "[Nested=inside_sync] sync NativeInsertText(nsString aStringToInsert);",
         "sync NativeInsertText(nsString aStringToInsert);",
         "native insert request must remain inside-sync for nested snapshot delivery"),
        ("dom/ipc/BrowserChild.cpp",
         "if (aEvent.mMessage == eKeyPress ||\n      aEvent.mKeyNameIndex == KEY_NAME_INDEX_Backspace) {\n    if (mPuppetWidget) {\n      mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit();\n    }\n  }",
         "if (aEvent.mMessage == eKeyPress) {\n    if (mPuppetWidget) {\n      mPuppetWidget->PublishNativeTextInputStateAfterSynchronousEdit();\n    }\n  }",
         "native backspace must publish the updated state"),
        ("dom/ipc/BrowserChild.cpp",
         "state.mSequence = ++mNativeTextInputSequence;",
         "AppendNativeTextInputLineBoundaries(state);\n  state.mSequence = ++mNativeTextInputSequence;",
         "per-update line-boundary hot-path prohibition"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "mEditable.mTextDropSession) {",
         "mEditable.mDropSession) {",
         "UIKit text-drop state member contract"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "[self setupTextDragInteractions];",
         "[self setupDragDropInteractions];",
         "startup text-drag selector linkage"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "[self teardownTextDragInteractions];",
         "[self teardownDragDropInteractions];",
         "teardown text-drag selector linkage"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "[adjustment respondsToSelector:@selector(hasActiveTouch)] &&\n             adjustment.hasActiveTouch &&\n             [adjustment respondsToSelector:@selector(extentPoint)]",
         "[adjustment respondsToSelector:@selector(hasActiveTouch)] &&\n             adjustment.hasActiveTouch",
         "range-adjustment extentPoint runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "([mEditable.mEditableTextInteraction respondsToSelector:@selector(inGesture)] &&\n       mEditable.mEditableTextInteraction.inGesture)",
         "mEditable.mEditableTextInteraction.inGesture",
         "editable UITextInteraction inGesture runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "([mEditable.mReadOnlyTextInteraction respondsToSelector:@selector(inGesture)] &&\n       mEditable.mReadOnlyTextInteraction.inGesture)",
         "mEditable.mReadOnlyTextInteraction.inGesture",
         "read-only UITextInteraction inGesture runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if ([interaction respondsToSelector:@selector(assistantDelegate)] &&\n      [interaction respondsToSelector:@selector(setAssistantDelegate:)]) {\n    interaction.assistantDelegate = self;",
         "if (YES) {\n    interaction.assistantDelegate = self;",
         "assistantDelegate attach runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if ([interaction respondsToSelector:@selector(assistantDelegate)] &&\n      [interaction respondsToSelector:@selector(setAssistantDelegate:)]) {\n    if (interaction.assistantDelegate == self)",
         "if (YES) {\n    if (interaction.assistantDelegate == self)",
         "assistantDelegate detach runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "- (void)attachToInteractions {\n  UITextInteraction* interaction = nil;\n  if ([mAssistant respondsToSelector:@selector(interactions)]) {\n    interaction = [mAssistant interactions];",
         "- (void)attachToInteractions {\n  UITextInteraction* interaction = nil;\n  if (YES) {\n    interaction = [mAssistant interactions];",
         "interaction assistant attach getter runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "- (void)detach {\n  UITextInteraction* interaction = nil;\n  if ([mAssistant respondsToSelector:@selector(interactions)]) {\n    interaction = [mAssistant interactions];",
         "- (void)detach {\n  UITextInteraction* interaction = [mAssistant interactions];",
         "interaction assistant detach getter runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "static id TextSelectionViewForAssistant(\n    id<GeckoTextInteractionAssistant> aAssistant) {\n  return [aAssistant respondsToSelector:@selector(textSelectionView)]\n             ? [aAssistant textSelectionView]\n             : nil;\n}",
         "static id TextSelectionViewForAssistant(\n    id<GeckoTextInteractionAssistant> aAssistant) {\n  return [aAssistant textSelectionView];\n}",
         "textSelectionView getter runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "- (id)forwardingTargetForSelector:(SEL)aSelector {\n  if ([mAssistant respondsToSelector:aSelector]) {\n    return mAssistant;\n  }\n  return [super forwardingTargetForSelector:aSelector];\n}",
         "- (id)forwardingTargetForSelector:(SEL)aSelector {\n  return mAssistant;\n}",
         "UIKit assistant forwarding target runtime guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "- (mozilla::LayoutDeviceIntPoint)geckoPointForViewPoint:(CGPoint)aPoint {",
         "- (mozilla::LayoutDeviceIntPoint)geckoPointForViewPoint_REMOVED:(CGPoint)aPoint {",
         "missing ChildView geckoPointForViewPoint implementation"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "NSToIntRound(aPoint.x * scale)",
         "std::round(aPoint.x * scale)",
         "UIKit coordinate rounding must match Gecko touch dispatch"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "const LayoutDevicePoint offset =",
         "const CGPoint contentTranslation = [view contentTranslation];\n  const LayoutDevicePoint offset =",
         "pinned 0.24.3 selection-transform selector compatibility"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "handler->SynchronizeTextInputState(false, true, true);\n    [self scrollSelectionToVisible:NO];\n    [self selectionGeometryChanged];",
         "text input scroll request coalescing"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "handler->SynchronizeTextInputState(false, true, true);",
         "handler->SynchronizeTextInputState();",
         "post-edit pushed-state synchronization"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "aUsePushedState = false;",
         "aUsePushedState = true;",
         "pushed-state synchronous fallback"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (!latest ||\n      (mNativeTextInputState &&\n       latest == &mNativeTextInputState.ref())) {\n    return Nothing();",
         "if (latest ||\n      (mNativeTextInputState &&\n       latest == &mNativeTextInputState.ref())) {\n    return Nothing();",
         "missing pushed snapshot must trigger synchronous fallback"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (!pushed.mSucceeded || !pushed.mSelectable) {\n    mNativeTextInputState.reset();\n    return nullptr;\n  }",
         "if (!pushed.mSucceeded || !pushed.mSelectable) {\n    return nullptr;\n  }",
         "newer invalid pushed snapshot cache invalidation"),

        ("widget/uikit/GeckoEditableSupport.mm",
         "if ([self isEditable] && widget == mGeckoChild) {\n    mGeckoChild->DismissSoftwareKeyboard();",
         "if ([self isEditable]) {\n    mGeckoChild->DismissSoftwareKeyboard();",
         "keyboard dismissal focused-widget guard"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "[self unmarkText];\n\n    NativeTextInputRequest request;\n    request.mQuery = NativeTextInputQuery::BlurFocusedInput;",
         "NativeTextInputRequest request;\n    request.mQuery = NativeTextInputQuery::BlurFocusedInput;",
         "keyboard dismissal must finalize active IME composition"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (handler && handler->InsertText(aText)) {\n    handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::CommittedText);\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "if (handler && handler->InsertText(aText)) {\n    handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::CommittedText);\n    handler->SynchronizeTextInputState();\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "committed-text pushed-state fast path"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (handler->SetMarkedText(aText.string, aRange, styles)) {\n    handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::MarkedText);\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "if (handler->SetMarkedText(aText.string, aRange, styles)) {\n    handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::MarkedText);\n    handler->SynchronizeTextInputState();\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "IME marked-text pushed-state fast path"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "    ++mNativeTextInputFocusGeneration;\n    mNativeTextInputState.reset();",
         "    ++mNativeTextInputFocusGeneration;",
         "focus change cached snapshot reset"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "const dom::TabId browserTabId = aBrowser.GetTabId();\n  if (!mNativeTextInputStateBrowserTabId ||\n      mNativeTextInputStateBrowserTabId.ref() != browserTabId) {\n    mNativeTextInputState.reset();\n    mNativeTextInputStateBrowserTabId = Some(browserTabId);\n  }",
         "",
         "actor-local sequence owner validation"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (!aFallbackToQuery) {",
         "if (true) {",
         "pushed-state path must preserve synchronous stale-snapshot fallback"),
        ("dom/ipc/BrowserChild.cpp",
         "if (IPCOpen() && mPuppetWidget) {\n    SendNativeTextInputPositionChanged();",
         "if (IPCOpen() && mPuppetWidget &&\n      !mPuppetWidget->GetInputContext().mIMEState.IsEditable()) {\n    SendNativeTextInputPositionChanged();",
         "editable position-only notification IPC"),
        ("widget/PuppetWidget.cpp",
         "if (!NotifyNativeTextInputPositionChanged()) {",
         "if (!NotifyNativeTextInputStateChanged(true)) {",
         "position changes must not push full text snapshots"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (UsesPushedTextInputState() && !mSynchronizingNativeTextInputState &&\n      mNativeTextInputStateDirty) {",
         "if (UsesPushedTextInputState() && !mSynchronizingNativeTextInputState) {",
         "pushed-state geometry refresh must remain reachable"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (!SynchronizeTextInputState(true, true)) {",
         "if (SynchronizeTextInputState(true, true)) {",
         "failed pushed-state synchronization must stop before geometry refresh"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (handler && handler->InsertText(aText)) {\n    handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::CommittedText);\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "if (handler && handler->InsertText(aText)) {\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self refreshSelectionUI];",
         "per-keystroke committed-text selection refresh"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "if (handler->SetMarkedText(aText.string, aRange, styles)) {\n    handler->RecordNativeTextInputEdit(\n        TextInputHandler::NativeTextInputEditType::MarkedText);\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self selectionGeometryChanged];",
         "if (handler->SetMarkedText(aText.string, aRange, styles)) {\n    handler->SynchronizeTextInputState(false, true, true);\n    [self scheduleSelectionScroll];\n    [self refreshSelectionUI];",
         "per-keystroke IME composition selection refresh"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "- (void)applySelectionGeometryChange {\n  mEditable.mPendingSelectionGeometryRefresh = NO;",
         "- (void)applySelectionGeometryChange {\n  mEditable.mPendingSelectionGeometryRefresh = YES;",
         "coalesced geometry refresh must release its pending latch"),
        ("widget/uikit/GeckoEditableSupport.mm",
         "- (void)scheduleSelectionScroll {\n  [NSObject cancelPreviousPerformRequestsWithTarget:self\n                                           selector:@selector(applyPendingSelectionScroll)\n                                             object:nil];\n  [self performSelector:@selector(applyPendingSelectionScroll)\n             withObject:nil\n             afterDelay:0.15",
         "- (void)scheduleSelectionScroll {\n  [NSObject cancelPreviousPerformRequestsWithTarget:self\n                                           selector:@selector(applyPendingSelectionScroll)\n                                             object:nil];\n  [self performSelector:@selector(applyPendingSelectionScroll)\n             withObject:nil\n             afterDelay:0",
         "input scroll debounce"),
        ("widget/uikit/GeckoEditableSupport.mm",
         """if (updateKeyboard) {
    if (RefPtr<widget::TextInputHandler> handler = [self textHandler]) {
      handler->NativeTextInputState();
    }
    UIKeyboardImpl*""",
         """if (RefPtr<widget::TextInputHandler> handler = [self textHandler]) {
    handler->NativeTextInputState();
  }

  if (updateKeyboard) {
    UIKeyboardImpl*""",
         "unconditional geometry-refresh native-state prefetch"),
        ("widget/uikit/GeckoEditableSupport.mm",
         """if (@available(iOS 16.0, *)) {
    if (![self isFirstResponder] || mEditable.mTextDragSession ||
        mEditable.mTextDropSession) {
      [self updateEditMenu];
    }
  }""",
         """if (@available(iOS 16.0, *)) {
    [self updateEditMenu];
  }""",
         "iOS 16 focused-editing edit-menu fast path"),
        ("widget/uikit/GeckoEditableSupport.mm",
         """if (![self isFirstResponder] || mEditable.mTextDragSession ||
        mEditable.mTextDropSession ||
        (mEditable.mShowingTextStyleOptions && ![self hasSelection])) {
      [self updateEditMenu];
    }""",
         "[self updateEditMenu];",
         "iOS 15 focused-editing edit-menu fast path"),
        ("dom/events/ContentEventHandler.cpp",
         "(aRequest.mQuery == NativeTextInputQuery::State ||\n       aRequest.mQuery == NativeTextInputQuery::CompositionState) &&\n      MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info);",
         "(aRequest.mQuery == NativeTextInputQuery::State ||\n       aRequest.mQuery == NativeTextInputQuery::CompositionState) &&\n      true;",
         "state-snapshot InitCommon timing opt-in gate"),
        ("dom/events/ContentEventHandler.cpp",
         "aRequest.mQuery == NativeTextInputQuery::CompositionState",
         "aRequest.mQuery == NativeTextInputQuery::Appearance",
         "composition-state InitCommon timing coverage"),
        ("dom/ipc/BrowserChild.cpp",
         "if (!MOZ_LOG_TEST(sNativeTextInputLog, LogLevel::Info)) {\n    return;\n  }\n\n  ++mNativeTextInputInitCommonCount;",
         "if (true) {\n    return;\n  }\n\n  ++mNativeTextInputInitCommonCount;",
         "InitCommon duration recorder opt-in guard"),
        ("dom/events/ContentEventHandler.cpp",
         "if (mDocument) {\n      if (dom::BrowserChild* browser =",
         "if (true) {\n      if (dom::BrowserChild* browser =",
         "InitCommon duration recorder document guard"),
    ]
    for case_index, (rel, old, new, label) in enumerate(cases):
        case_dir = temp / ("case-" + str(case_index))
        shutil.copytree(temp / "engine", case_dir / "engine")
        mutate_case(case_dir, rel, old, new, label)

print("All GPT input validator mutation tests passed.")
