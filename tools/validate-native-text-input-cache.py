#!/usr/bin/env python3
"""Focused source invariants for the iOS native text-input state cache.

Run after the complete Gecko patch series has been applied. This checks the
push/cache path used by editable controls; it does not claim to replace a
compiler build or device-level IME testing.
"""
from pathlib import Path
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".") / "engine/firefox"

files = {
    "child": root / "dom/ipc/BrowserChild.cpp",
    "parent": root / "dom/ipc/BrowserParent.cpp",
    "parent_h": root / "dom/ipc/BrowserParent.h",
    "child_h": root / "dom/ipc/BrowserChild.h",
    "ipdl": root / "dom/ipc/PBrowser.ipdl",
    "puppet": root / "widget/PuppetWidget.cpp",
    "handler_h": root / "widget/uikit/TextInputHandler.h",
    "editable": root / "widget/uikit/GeckoEditableSupport.mm",
    "native": root / "widget/NativeTextInput.h",
}

missing = [f"{name}: {path}" for name, path in files.items() if not path.is_file()]
if missing:
    raise SystemExit("Missing native text-input source files:\n  " + "\n  ".join(missing))

src = {name: path.read_text() for name, path in files.items()}
errors = []

def require(name, needle, description):
    if needle not in src[name]:
        errors.append(description)

# Content process publishes versioned snapshots after native IME state changes.
require("child", "state.mSequence = ++mNativeTextInputSequence;",
        "Content-process text-input snapshots are not monotonically sequenced")
require("child", "SendNativeTextInputStateChanged(state);",
        "Content process does not push native text-input state to the parent")
require("child", "AppendNativeTextInputLineBoundaries(state);",
        "Pushed snapshots omit precomputed line-boundary data")
require("child", "aReply->mSequence = mNativeTextInputSequence;",
        "Synchronous query replies do not carry the current sequence")

# Parent caches the pushed state rather than querying the child for every UIKit read.
require("parent", "BrowserParent::RecvNativeTextInputStateChanged(",
        "Parent-side state-update IPC handler is missing")
require("parent", "mNativeTextInputState = aState;",
        "Parent does not retain the latest pushed text-input snapshot")
require("parent", "TransformNativeTextInputReply(mNativeTextInputState, *offset);",
        "Cached snapshot geometry is not transformed into parent coordinates")
require("parent_h", "const mozilla::NativeTextInputReply& NativeTextInputState() const",
        "BrowserParent does not expose its cached text-input snapshot")
require("parent_h", "NativeTextInputReply mNativeTextInputState;",
        "BrowserParent cache storage is missing")

# IPC contract distinguishes asynchronous state pushes from synchronous edits/queries.
for needle, description in [
    ("async NativeTextInputStateChanged(NativeTextInputReply state)",
     "Text-input state push is not asynchronous"),
    ("sync NativeKeyEvent(", "Native key-event reply path is missing"),
    ("sync NativeCompositionEvent(", "Native composition-event path is missing"),
    ("sync QueryNativeTextInput(", "Native text-input query IPC is missing"),
    ("sync NativeSelectionEvent(", "Native selection-event reply path is missing"),
]:
    require("ipdl", needle, description)

# Editable widgets publish state when focus/IME state changes.
require("puppet", "NotifyNativeTextInputStateChanged(gotFocus)",
        "PuppetWidget does not publish state on IME focus changes")
require("puppet", "browserChild->NotifyNativeTextInputStateChanged(aHasFocus);",
        "PuppetWidget state notification is not forwarded to BrowserChild")
require("child_h", "void NotifyNativeTextInputStateChanged(bool aHasFocus);",
        "BrowserChild notification declaration is missing")

# UIKit uses the pushed snapshot for cacheable caret/selection geometry queries.
require("handler_h", "bool UsesPushedTextInputState();",
        "TextInputHandler lacks pushed-state mode declaration")
require("handler_h", "bool SynchronizeTextInputState(bool aNotifyInputDelegate = false,",
        "TextInputHandler cache synchronization declaration is missing")
require("editable", "const bool cacheableQuery = geometryQuery || lineQuery;",
        "Caret/selection/line queries are not classified for cache use")
require("editable", "if (cacheableQuery && UsesPushedTextInputState())",
        "Editable controls do not prefer pushed state for cacheable queries")
require("editable", "cachedState = LatestTextInputState(*browser);",
        "Cacheable queries do not read the newest pushed snapshot")
require("editable", "if (!hasCachedReply) {",
        "Cache miss fallback is not explicit")
require("editable", "if (!browser->QueryNativeTextInput(aRequest, aReply))",
        "Cache miss does not retain the Gecko query fallback")
require("editable", "pushed.mSequence <= mNativeTextInputState->mSequence",
        "Older pushed snapshots can overwrite newer UIKit state")
require("editable", "SynchronizeTextInputState(true, true)",
        "UIKit state refresh does not consume pushed snapshots")
require("editable", "aUsePushedState ? reply.mSucceeded && reply.mSelectable",
        "Pushed-state synchronization does not validate successful selectable state")
require("editable", "return !Destroyed() && mWidget->GetInputContext().mIMEState.IsEditable();",
        "Pushed-state mode is not restricted to editable controls")
require("native", "uint64_t mSequence = 0;",
        "NativeTextInputReply has no sequence field")

if errors:
    print("Native text-input cache validation FAILED:")
    for error in errors:
        print(f" - {error}")
    raise SystemExit(1)

print("Native text-input cache invariants passed.")
