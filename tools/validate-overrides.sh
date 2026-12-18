#!/bin/bash
set -euo pipefail

SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"

require() {
  local file="$1"
  local expected="$2"
  if ! grep -Fq -- "$expected" "$SOURCE_ROOT/$file"; then
    echo "Validation failed: '$expected' missing from $file" >&2
    exit 1
  fi
}

for file in \
  "browser/Reynard/Client/Preferences/BrowserPreferences.swift" \
  "browser/Reynard/Client/Preferences/RuntimePreferences.swift" \
  "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" \
  "browser/Reynard/SceneDelegate.swift" \
  "browser/Reynard/Client/TabManagement/TabManager.swift" \
  "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" \
  "browser/GeckoView/Session/GeckoSession.swift" \
  "browser/Reynard/Client/SessionManagement/SessionManager.swift" \
  "browser/Reynard/Client/Stores/FaviconStore.swift" \
  "browser/Reynard.xcodeproj/project.pbxproj" \
  "tools/release/create-ipa.sh" \
  "browser/Reynard/Entitlements/Reynard.private.entitlements" \
  "browser/Helper/Entitlements/Reynard-Helper.private.entitlements" \
  "browser/Reynard/Resources/Info.plist" \
  "browser/Extensions/OpenIn/OpenInViewController.swift" \
  ".github/source.json" \
  "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" \
  "patches/media/libcubeb/src/cubeb_audiounit_ios.mm.patch" \
  "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" \
  "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" \
  "engine/firefox/gfx/layers/ImageContainer.cpp" \
  "engine/firefox/dom/media/platforms/apple/AppleDecoderModule.cpp" \
  "engine/firefox/dom/webauthn/moz.build" \
  "engine/firefox/dom/ipc/PContent.ipdl" \
  "engine/firefox/devtools/shared/moz.build" \
  "engine/firefox/devtools/shared/heapsnapshot/PHeapSnapshotTempFileHelper.ipdl"; do
  [[ -f "$SOURCE_ROOT/$file" ]] || { echo "Missing expected source file: $file" >&2; exit 1; }
done

# App-level preferences and settings UI.
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'return .lastTab'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'HomepageOpeningScreen.lastTab.rawValue'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'key("ScreenAwakeSettings", "enabled"): true'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'key("VideoDecoderSettings", "forceHardware"): true'
require "browser/Reynard/Client/Preferences/BrowserPreferences.swift" 'media.apple.hardware-video-decoding.force'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case screenAwake'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'ScreenAwakeSettingsCell()'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case videoDecoding'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'VideoDecoderSettingsCell()'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'Force Hardware Video Decoding (iOS 17+)'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'if #available(iOS 17.0, *)'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'hardwareSwitch.isEnabled = false'
require "browser/Reynard/Client/Preferences/RuntimePreferences.swift" 'media.apple.hardware-video-decoding.force'
require "browser/Reynard/SceneDelegate.swift" 'UIApplication.shared.isIdleTimerDisabled = Prefs.ScreenAwakeSettings.isEnabled'
require "browser/Reynard/SceneDelegate.swift" 'UIApplication.shared.isIdleTimerDisabled = false'

# Defer per-session handler construction/listener registration until the session is opened.
require "browser/GeckoView/Session/GeckoSession.swift" 'private var didRegisterSessionHandlers = false'
require "browser/GeckoView/Session/GeckoSession.swift" 'private func registerSessionHandlersIfNeeded()'
require "browser/GeckoView/Session/GeckoSession.swift" 'guard !didRegisterSessionHandlers else { return }'
require "browser/GeckoView/Session/GeckoSession.swift" 'didRegisterSessionHandlers = true'
require "browser/GeckoView/Session/GeckoSession.swift" 'registerSessionHandlersIfNeeded()'
require "browser/GeckoView/Session/GeckoSession.swift" 'AddonRuntime.shared.register(sessionListener: addonSessionListener)'
python3 - "$SOURCE_ROOT/browser/GeckoView/Session/GeckoSession.swift" <<'PY'
from pathlib import Path
import sys

source = Path(sys.argv[1]).read_text()
class_start = source.index("public class GeckoSession")
init_start = source.index("    public init(", class_start)
open_start = source.index("    public func open(", init_start)
if "dispatcher.addListener" in source[init_start:open_start]:
    raise SystemExit("Validation failed: Gecko session handlers are still eagerly registered in init.")
if "AddonRuntime.shared.register(sessionListener: addonSessionListener)" in source[init_start:open_start]:
    raise SystemExit("Validation failed: Reader View bridge is still initialized for unopened sessions.")
if "for sessionHandler in sessionHandlers" in source[init_start:open_start]:
    raise SystemExit("Validation failed: session handler objects are still eagerly materialized in init.")
addon_registration_start = source.index("    private func registerAddonSessionListenerIfNeeded()", class_start)
addon_registration_end = source.index("    private func registerSessionHandlersIfNeeded()", addon_registration_start)
if addon_registration_start >= init_start or addon_registration_end >= init_start:
    raise SystemExit("Validation failed: deferred registration helpers must be defined before init.")
addon_registration_block = source[addon_registration_start:addon_registration_end]
if "guard !didRegisterAddonSessionListener else { return }" not in addon_registration_block:
    raise SystemExit("Validation failed: Reader View bridge registration is not one-shot.")
if "didRegisterAddonSessionListener = true" not in addon_registration_block:
    raise SystemExit("Validation failed: Reader View bridge registration guard is never committed.")
if "AddonRuntime.shared.register(sessionListener: addonSessionListener)" not in addon_registration_block:
    raise SystemExit("Validation failed: deferred Reader View bridge registration is incomplete.")
registration_start = source.index("    private func registerSessionHandlersIfNeeded()", class_start)
registration_end = source.index("    // MARK: - Lifecycle", registration_start)
registration_block = source[registration_start:registration_end]
if "guard !didRegisterSessionHandlers else { return }" not in registration_block:
    raise SystemExit("Validation failed: session handler registration is not one-shot.")
if "for sessionHandler in sessionHandlers" not in registration_block or "dispatcher.addListener(type: type, listener: sessionHandler)" not in registration_block:
    raise SystemExit("Validation failed: deferred session handler registration is incomplete.")
PY
session_open_block=$(sed -n '/^    public func open(/,/^    public func isOpen()/p' "$SOURCE_ROOT/browser/GeckoView/Session/GeckoSession.swift")
addon_line=$(printf '%s\n' "$session_open_block" | grep -n 'registerAddonSessionListenerIfNeeded()' | head -n 1 | cut -d: -f1)
register_line=$(printf '%s\n' "$session_open_block" | grep -n 'registerSessionHandlersIfNeeded()' | head -n 1 | cut -d: -f1)
window_line=$(printf '%s\n' "$session_open_block" | grep -n 'GeckoViewOpenWindow(' | head -n 1 | cut -d: -f1)
if [[ -z "$addon_line" || -z "$register_line" || -z "$window_line" || "$addon_line" -ge "$register_line" || "$register_line" -ge "$window_line" ]]; then
  echo "Validation failed: Reader View and session handlers must be registered before GeckoViewOpenWindow." >&2
  exit 1
fi

# Existing startup/session behavior and background flush coalescing.
require "browser/Reynard/Client/TabManagement/TabManager.swift" 'switch HomepageOpeningScreen.lastTab'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" 'let openingScreen = HomepageOpeningScreen.lastTab'
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/Homepage/HomepagePreferencesViewController.swift" 'cell.selectionStyle = .none'
require "browser/GeckoView/Session/GeckoSession.swift" 'flushOnDeactivation: Bool = true'
require "browser/GeckoView/Session/GeckoSession.swift" 'if !active && flushOnDeactivation'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'didPersistSessionStateForBackground'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'flushOnDeactivation: isForeground || (!didPersistSessionStateForBackground && sessionStateBackgroundTask == .invalid)'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'didPersistSessionStateForBackground = true'
require "browser/Reynard/Client/SessionManagement/SessionManager.swift" 'didPersistSessionStateForBackground = false'

# Favicon cache maintenance must not run a full expiry sweep on every read.
require "browser/Reynard/Client/Stores/FaviconStore.swift" 'private static let pruneInterval: TimeInterval = 24 * 60 * 60'
require "browser/Reynard/Client/Stores/FaviconStore.swift" 'private var lastPruneAt: Date?'
require "browser/Reynard/Client/Stores/FaviconStore.swift" 'Self.pruneInterval'

# Drop diagnostic-only about:checkerboard and about:processes UI from the Gecko
# production directory graph. These pages are not browser runtime services.
if grep -Fq '"aboutcheckerboard"' "$SOURCE_ROOT/engine/firefox/toolkit/components/moz.build"; then
  echo "Validation failed: diagnostic about:checkerboard module remains in the production graph." >&2
  exit 1
fi
if grep -Fq '"aboutmemory"' "$SOURCE_ROOT/engine/firefox/toolkit/components/moz.build"; then
  echo "Validation failed: diagnostic about:memory page remains in the production graph." >&2
  exit 1
fi
if grep -Fq '"aboutprocesses"' "$SOURCE_ROOT/engine/firefox/toolkit/components/moz.build"; then
  echo "Validation failed: diagnostic about:processes module remains in the production graph." >&2
  exit 1
fi
# about:webauthn is a Firefox diagnostic UI, not the WebAuthn implementation.
# Keep the DOM WebAuthn API while excluding only this internal chrome page.
if grep -Fq '"aboutwebauthn"' "$SOURCE_ROOT/engine/firefox/toolkit/components/moz.build"; then
  echo "Validation failed: diagnostic about:webauthn page remains in the production graph." >&2
  exit 1
fi
require "engine/firefox/dom/webauthn/moz.build" 'UNIFIED_SOURCES'

# Keep the minimal DevTools server build because PContent.ipdl unconditionally
# includes PHeapSnapshotTempFileHelper.ipdl. The browser app still removes all
# remote-debugging settings and runtime activation; the DevTools client stays out.
require "engine/firefox/browser/moz.configure" 'imply_option("MOZ_DEVTOOLS", "server")'
require "engine/firefox/toolkit/moz.configure" 'choices=("all", "server")'
require "engine/firefox/toolkit/moz.configure" 'default="server"'
require "engine/firefox/dom/ipc/PContent.ipdl" 'include protocol PHeapSnapshotTempFileHelper;'
require "engine/firefox/devtools/shared/moz.build" '"heapsnapshot"'
require "engine/firefox/devtools/shared/heapsnapshot/PHeapSnapshotTempFileHelper.ipdl" 'manager PContent;'
python3 - "$SOURCE_ROOT/engine/firefox/devtools/moz.build" <<'PY'
from pathlib import Path
import re
import sys

root = Path(sys.argv[1]).parents[1]
source = Path(sys.argv[1]).read_text()
expected = re.compile(
    r'(?m)^if CONFIG\["MOZ_DEVTOOLS"\] in \("all", "server"\):\n'
    r'    DIRS \+= \[\n'
    r'        "platform",\n'
    r'        "server",\n'
    r'        "shared",\n'
    r'        "startup",\n'
    r'    \]'
)
if not expected.search(source):
    raise SystemExit("Validation failed: the server-only DevTools build graph is incomplete.")
if 'if CONFIG["MOZ_DEVTOOLS"] == "all":' not in source or '"client"' not in source:
    raise SystemExit("Validation failed: the DevTools client must remain restricted to MOZ_DEVTOOLS=all.")
browser_config = root / "browser/moz.configure"
if 'imply_option("MOZ_DEVTOOLS", "server")' not in browser_config.read_text():
    raise SystemExit("Validation failed: browser configuration must select the server-only DevTools mode.")
shared_build = root / "devtools/shared/moz.build"
if '"heapsnapshot"' not in shared_build.read_text():
    raise SystemExit("Validation failed: the heapsnapshot IPDL directory is not in the shared build graph.")
ipdl = root / "devtools/shared/heapsnapshot/PHeapSnapshotTempFileHelper.ipdl"
if not ipdl.is_file():
    raise SystemExit("Validation failed: PHeapSnapshotTempFileHelper.ipdl is missing.")
pcontent = (root / "dom/ipc/PContent.ipdl").read_text()
if "include protocol PHeapSnapshotTempFileHelper;" not in pcontent:
    raise SystemExit("Validation failed: PContent.ipdl no longer matches the required heap-snapshot IPC dependency.")
PY

# Gecko-side patches must be present in the Firefox submodule after apply-patches.sh.
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'dispatch_async(ProcessPriorityQueue(), ^{'
priority_mapping=$(sed -n '/case PROCESS_PRIORITY_PREALLOC:/,/^+  }/p' "$SOURCE_ROOT/patches/ipc/glue/NSExtensionProcessPriority.mm.patch")
if ! printf '%s\n' "$priority_mapping" | grep -A2 -F 'case PROCESS_PRIORITY_BACKGROUND_PERCEIVABLE:' | grep -Fq 'return ProcessTier::NonInteractive;'; then
  echo "Validation failed: BACKGROUND_PERCEIVABLE must map to NonInteractive scheduling." >&2
  exit 1
fi
require "patches/dom/media/platforms/apple/AppleDecoderModule.zzz-ios15-hardware-capability-unknown.patch" 'VT hardware session state is unavailable'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" 'CreateDecoderSpecification(bool aRequireHardware)'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'media.apple.hardware-video-decoding.force'
# The strong decoder reference must be a member of the nested AppleFrameRef,
# not AppleVTDecoder itself or an unrelated class scope.
python3 - "$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" "$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" <<'PY'
from pathlib import Path
import sys

header = Path(sys.argv[1]).read_text()
source = Path(sys.argv[2]).read_text()
class_start = header.index("class AppleFrameRef")
body_start = header.index("{", class_start)
body_end = header.index("\n  };", body_start)
frame_body = header[body_start:body_end]
if frame_body.count("RefPtr<AppleVTDecoder> decoder;") != 1:
    raise SystemExit("Validation failed: AppleFrameRef must own exactly one strong AppleVTDecoder reference.")
if "RefPtr<AppleVTDecoder> decoder;" in header[:class_start]:
    raise SystemExit("Validation failed: decoder owner was inserted outside AppleFrameRef.")
if "NS_INLINE_DECL_THREADSAFE_REFCOUNTING(AppleFrameRef);" not in frame_body:
    raise SystemExit("Validation failed: AppleFrameRef must be independently reference counted.")
if "Atomic<bool> callbackInvoked{false};" not in frame_body:
    raise SystemExit("Validation failed: AppleFrameRef must track callback consumption atomically.")
if "RefPtr<AppleVTDecoder> aDecoder" not in frame_body or "decoder(aDecoder)" not in frame_body:
    raise SystemExit("Validation failed: AppleFrameRef constructor does not initialize its decoder owner.")
callback_start = source.index("static void PlatformCallback(")
callback_end = source.index("\n}", callback_start)
callback = source[callback_start:callback_end]
if "static_cast<AppleVTDecoder*>(decompressionOutputRefCon)" in callback:
    raise SystemExit("Validation failed: callback still dereferences the non-owning session refcon.")
if "RefPtr<AppleVTDecoder::AppleFrameRef> frameRef = dont_AddRef(" not in callback:
    raise SystemExit("Validation failed: callback does not adopt its transferred frame reference.")
if "frameRef->callbackInvoked = true;" not in callback or "frameRef->decoder.get()" not in callback:
    raise SystemExit("Validation failed: callback does not mark consumption and obtain the decoder through the frame owner.")
if "VTDecompressionOutputCallbackRecord cb = {PlatformCallback, nullptr};" not in source:
    raise SystemExit("Validation failed: VideoToolbox callback refcon must remain non-owning.")
if "RefPtr<AppleFrameRef> frameRef = CreateAppleFrameRef(aSample);" not in source:
    raise SystemExit("Validation failed: the newly allocated frame reference must be AddRef'd, not adopted as pre-refcounted.")
if "dont_AddRef(CreateAppleFrameRef(aSample))" in source:
    raise SystemExit("Validation failed: a zero-refcount newly allocated frame must not be wrapped with dont_AddRef.")
if "RefPtr<AppleFrameRef> callbackFrameOwner = frameRef;" not in source:
    raise SystemExit("Validation failed: decode submission does not retain a distinct callback reference.")
if "AppleFrameRef* callbackFrameRef = callbackFrameOwner.forget().take();" not in source:
    raise SystemExit("Validation failed: callback reference is not explicitly transferred out of RefPtr ownership.")
if "NS_SUCCEEDED(waitRv) && !frameRef->callbackInvoked" not in source:
    raise SystemExit("Validation failed: failed decode submission does not wait before reclaiming an unconsumed callback reference.")
if "dont_AddRef(callbackFrameRef)" not in source:
    raise SystemExit("Validation failed: unconsumed callback reference is not reclaimed after a successful wait.")
if "else if (NS_FAILED(waitRv))" not in source or "retaining callback ownership" not in source:
    raise SystemExit("Validation failed: failed callback wait must retain the outstanding callback reference.")
if "const AppleFrameRef& aFrameRef" not in source:
    raise SystemExit("Validation failed: OutputFrame must not copy the atomic callback state.")
PY
require "engine/firefox/gfx/layers/ImageContainer.cpp" 'kMaxRecycledBuffers = 2'
require "engine/firefox/gfx/layers/ImageContainer.cpp" 'kMaxRecycledBytes = 32ull * 1024 * 1024'
require "engine/firefox/gfx/layers/ImageContainer.cpp" 'static_cast<uint64_t>(mRecycledBuffers.Length()) + 1'
require "engine/firefox/gfx/layers/ImageContainer.cpp" 'mRecycledBuffers.Length() >= kMaxRecycledBuffers ||'

# Context listener removal is idempotent: teardown/error paths may converge.
require "patches/media/libcubeb/src/cubeb_audiounit_ios.mm.patch" 'if (listener == sAudioSessionListeners.end()) {'
python3 - "$SOURCE_ROOT/patches/media/libcubeb/src/cubeb_audiounit_ios.mm.patch" <<'PY'
from pathlib import Path
import sys
source = Path(sys.argv[1]).read_text()
start = source.index('+extern "C" void cubeb_ios_remove_audio_session_listener(void* aContext) {')
end = source.index('+extern "C" bool cubeb_ios_update_audio_route(void* aContext) {', start)
body = source[start:end]
check = body.find('+    if (listener == sAudioSessionListeners.end()) {')
release = body.find('+    [listener->second.configuration release];')
if check < 0 or release < 0 or check > release:
    raise SystemExit("Validation failed: listener removal must check end() before dereferencing the iterator.")
PY

# The IOSurface producer fence must complete before GL texture import. A
# timeout is a dropped frame, never a successful external-image lock.
require "engine/firefox/gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp" 'if (!writeFence->ServerWait(mGL, TimeDuration::FromMilliseconds(10000))) {'
require "engine/firefox/gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp" 'return InvalidToWrExternalImage();'
require "engine/firefox/gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp" 'if (!CreateTextureForPlane(0, mGL, mSurface, &(mTextureHandles[0]))) {'
require "engine/firefox/gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp" 'DeleteTextureHandle();'
# The SurfaceDescriptorMacIOSurface IOSurfacePort migration is atomic across
# WebGPU, shared GL surfaces, texture-client producers, the IPDL schema, and
# texture-host consumers. prepare-upstream-overrides.sh must exclude all of
# those upstream patches until the complete producer/consumer graph is ported.
# The migration patch group must be absent after staging; checking only
# producer callsites would miss a partially installed schema/consumer patch.
for deferred_patch in \
  "dom/webgpu/SharedTextureMacIOSurface.cpp.patch" \
  "gfx/gl/SharedSurfaceIO.cpp.patch" \
  "gfx/layers/ipc/LayersSurfaces.ipdlh.patch" \
  "gfx/layers/opengl/MacIOSurfaceTextureClientOGL.cpp.patch" \
  "gfx/layers/opengl/MacIOSurfaceTextureHostOGL.cpp.patch"; do
  if [[ -e "$SOURCE_ROOT/patches/$deferred_patch" ]]; then
    echo "Validation failed: deferred IOSurface descriptor patch remains staged: $deferred_patch" >&2
    exit 1
  fi
done

for source in \
  "engine/firefox/dom/webgpu/SharedTextureMacIOSurface.cpp" \
  "engine/firefox/gfx/gl/SharedSurfaceIO.cpp" \
  "engine/firefox/gfx/layers/opengl/MacIOSurfaceTextureClientOGL.cpp"; do
  if grep -Fq "IOSurfacePort::FromSurface" "$SOURCE_ROOT/$source"; then
    echo "Validation failed: incomplete IOSurfacePort descriptor producer remains in $source." >&2
    exit 1
  fi
done
if grep -Fq "surfacePort().GetSurface()" "$SOURCE_ROOT/engine/firefox/gfx/layers/opengl/MacIOSurfaceTextureHostOGL.cpp"; then
  echo "Validation failed: texture-host consumer still requires the deferred IOSurfacePort descriptor field." >&2
  exit 1
fi
# IOSurfacePort helper hardening remains independent; do not confuse it with
# enabling the deferred SurfaceDescriptorMacIOSurface schema migration.
if grep -Fq "IOSurfacePort surfacePort;" "$SOURCE_ROOT/engine/firefox/gfx/layers/ipc/LayersSurfaces.ipdlh"; then
  echo "Validation failed: incomplete IOSurfacePort descriptor migration must not be applied." >&2
  exit 1
fi
# IOSurface Mach-send-right transport must fail closed on invalid surfaces/ports.
require "engine/firefox/gfx/layers/ipc/IOSurfacePort.h" 'bool IsValid() const { return mPort != nullptr; }'
require "engine/firefox/gfx/layers/ipc/IOSurfacePort.cpp" 'if (!IsValid()) {'
require "engine/firefox/gfx/layers/ipc/IOSurfacePort.cpp" 'if (!aSurface) {'
require "engine/firefox/gfx/layers/ipc/IOSurfacePort.cpp" 'UniqueMachSendRight port(IOSurfaceCreateMachPort(aSurface.get()));'
require "engine/firefox/gfx/layers/ipc/IOSurfacePort.cpp" 'if (!port) {'
surface_lock_block=$(sed -n '/^wr::WrExternalImage RenderMacIOSurfaceTextureHost::Lock(/,/^}/p' "$SOURCE_ROOT/engine/firefox/gfx/webrender_bindings/RenderMacIOSurfaceTextureHost.cpp")
fence_line=$(printf '%s\n' "$surface_lock_block" | grep -n 'writeFence->ServerWait' | head -n 1 | cut -d: -f1)
texture_line=$(printf '%s\n' "$surface_lock_block" | grep -n 'CreateTextureForPlane(0' | head -n 1 | cut -d: -f1)
if [[ -z "$fence_line" || -z "$texture_line" || "$fence_line" -ge "$texture_line" ]]; then
  echo "Validation failed: IOSurface producer fence must be waited before GL texture import." >&2
  exit 1
fi
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'retrying with Gecko default selection'
require "engine/firefox/dom/media/platforms/apple/AppleDecoderModule.cpp" 'VT hardware session state is unavailable on this iOS version'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" 'mHardwareAccelerationStateKnown'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" 'hardware state unknown'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'mHardwareAccelerationStateKnown = true'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'if (mHardwareAccelerationStateKnown) {'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'MediaInfoFlag::HardwareDecoding'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'MediaInfoFlag::SoftwareDecoding'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'UniquePtr<AppleFrameRef> frameRef(CreateAppleFrameRef(aSample))'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'frameRef.get(), &infoFlags'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'frameRef.release();'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'VTDecodeInfoFlags infoFlags = 0;'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'VideoToolbox flush wait failed'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'VideoToolbox drain wait failed'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'NS_ERROR_DOM_MEDIA_NEED_NEW_DECODER'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'FlushPromise::CreateAndReject(error, __func__)'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'DecodePromise::CreateAndReject(error, __func__)'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'return new AppleFrameRef(*aSample, RefPtr<AppleVTDecoder>(this));'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'frameRef->decoder.get()'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" '(void)decompressionOutputRefCon;'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'if (!frameRef || !frameRef->decoder)'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'AppleVTDecoder* decoder = frameRef->decoder.get();'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'mIsFlushing = true;'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'WaitForAsynchronousFrames();'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'VideoToolbox shutdown wait failed; retaining per-frame ownership'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp" 'VTDecompressionOutputCallbackRecord cb = {PlatformCallback, nullptr};'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" 'RefPtr<AppleVTDecoder> decoder;'
require "engine/firefox/dom/media/platforms/apple/AppleVTDecoder.h" 'if (!mHardwareAccelerationStateKnown)'

# Fail closed if the callback still dereferences the session-level raw decoder refcon.
if grep -Eq 'static_cast<AppleVTDecoder[[:space:]]*\*[[:space:]]*>\([[:space:]]*decompressionOutputRefCon' "$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp"; then
  echo "Validation failed: callback still casts the non-owning session refcon." >&2
  exit 1
fi

# Shutdown must close output before invalidating the VideoToolbox session.
shutdown_block=$(sed -n '/^void AppleVTDecoder::ProcessShutdown()/,/^}/p' "$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp")
shutdown_line=$(printf '%s\n' "$shutdown_block" | grep -n 'mIsFlushing = true;' | head -n 1 | cut -d: -f1)
wait_line=$(printf '%s\n' "$shutdown_block" | grep -n 'WaitForAsynchronousFrames();' | head -n 1 | cut -d: -f1)
invalidate_line=$(printf '%s\n' "$shutdown_block" | grep -n 'VTDecompressionSessionInvalidate(mSession)' | head -n 1 | cut -d: -f1)
if [[ -z "$shutdown_line" || -z "$wait_line" || -z "$invalidate_line" || "$shutdown_line" -ge "$wait_line" || "$wait_line" -ge "$invalidate_line" ]]; then
  echo "Validation failed: shutdown must gate output, wait for frames, then invalidate." >&2
  exit 1
fi

if [[ -e "$SOURCE_ROOT/patches/dom/media/platforms/apple/AppleVTDecoder.zz-video-diagnostics.patch" ]]; then
  echo "Redundant per-frame decoder diagnostics patch must not be installed." >&2
  exit 1
fi

python3 - "$SOURCE_ROOT/browser/Reynard.xcodeproj/project.pbxproj" <<'PY'
from pathlib import Path
import re
import sys

project = Path(sys.argv[1]).read_text()
found = set(re.findall(r'PRODUCT_BUNDLE_IDENTIFIER\s*=\s*"?([^";]+)"?\s*;', project))
expected = {"com.r2", "com.r2.Helper", "com.r2.OpenIn"}
missing = sorted(expected - found)
if missing:
    raise SystemExit(
        "Validation failed: expected bundle identifiers are missing: "
        + ", ".join(missing)
    )
PY

# The updater manager and update UI are intentionally deleted by the UI-removal overlay.
if [[ -e "$SOURCE_ROOT/browser/Reynard/Client/Startup/BrowserUpdates.swift" ]]; then
  echo "Validation failed: removed updater manager unexpectedly remains." >&2
  exit 1
fi


for needle in RemoteDebuggingSettingController DeveloperPreferencesViewController DeveloperSettings remoteDebuggingEnabled remoteDebuggingPort devtools.debugger.remote-enabled; do
  if grep -R -Fq "$needle" "$SOURCE_ROOT/browser/Reynard/Client"; then
    echo "Validation failed: remote-debugging reference remains: $needle" >&2
    exit 1
  fi
done
if [[ -e "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/DeveloperPreferencesViewController.swift" ]] || [[ -e "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/Advanced/Developer/RemoteDebuggingSettingController.swift" ]]; then
  echo "Validation failed: remote-debugging implementation files remain." >&2
  exit 1
fi

# Third-party WebExtensions are removed from the app surface; built-in Reader View messaging remains.
require "browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift" 'case .browsing:'
if grep -Fq 'case addons' "$SOURCE_ROOT/browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift"; then
  echo "Validation failed: Add-ons settings row is still exposed." >&2
  exit 1
fi
require "browser/Reynard/Client/Interface/BrowserViewController+AddressBar.swift" 'third-party action activation disabled'
require "browser/GeckoView/Addons/AddonRuntimeCommands.swift" 'Third-party add-on installation is disabled in this build'
require "browser/GeckoView/Addons/AddonRuntime.swift" 'super.init()'
if grep -Fq 'runtimeInstance.addListener(type: event.rawValue, listener: self)' "$SOURCE_ROOT/browser/GeckoView/Addons/AddonRuntime.swift"; then
  echo "Validation failed: global third-party add-on event listeners are still registered." >&2
  exit 1
fi
require "browser/GeckoView/Addons/AddonSession.swift" '"GeckoView:WebExtension:Connect"'
require "browser/GeckoView/Addons/AddonSession.swift" '"GeckoView:WebExtension:Message"'
if grep -Fq '"GeckoView:BrowserAction:Update"' "$SOURCE_ROOT/browser/GeckoView/Addons/AddonSession.swift"; then
  echo "Validation failed: third-party browser/page action listeners remain registered." >&2
  exit 1
fi
require "browser/Reynard/Client/SessionManagement/ReaderMode/ReaderModeController.swift" 'ensureBuiltIn('

# iOS thermal and GPU pressure callbacks must remain safe on future OS versions
# and when the GPU process singleton is not yet available.
require "patches/widget/uikit/nsAppShell.mm.patch" 'return u"unknown";'
require "patches/widget/uikit/nsAppShell.mm.patch" 'if (auto* gpuParent = gfx::GPUParent::GetSingleton()) {'
# RunningBoard is a private, optional API. Missing classes/selectors or a
# failed replacement assertion must not crash or discard the current tier.
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'if (!attributeClass ||'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'if (!attribute) {'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'if (![assertion acquireWithError:nil]) {'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" '- (void)invalidate;'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'if (tier == ProcessTier::Idle) {'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'dispatch_sync(ProcessPriorityQueue(), ^{'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'if (!names) {'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'keeps the current memory limit'
require "patches/ipc/glue/NSExtensionProcessPriority.mm.patch" 'return;'


# BrowserParent's iOS background-color receiver and replay helper share
# state; require the guarded member in the applied class declaration, not only
# the implementation patch, so a missing header hunk fails before compilation.
require "patches/dom/ipc/BrowserParent.h.patch" 'Maybe<nscolor> mBackgroundColor;'
require "engine/firefox/dom/ipc/BrowserParent.h" 'Maybe<nscolor> mBackgroundColor;'
require "engine/firefox/dom/ipc/BrowserParent.cpp" 'mBackgroundColor = Some(aColor);'
require "engine/firefox/dom/ipc/BrowserParent.cpp" 'if (mBackgroundColor) {'
require "engine/firefox/dom/ipc/BrowserParent.cpp" 'DispatchBackgroundColor(widget, *mBackgroundColor);'
python3 - "$SOURCE_ROOT/engine/firefox/dom/ipc/BrowserParent.h" <<'PY'
from pathlib import Path
import sys
header = Path(sys.argv[1]).read_text()
needle = "Maybe<nscolor> mBackgroundColor;"
if header.count(needle) != 1:
    raise SystemExit("Validation failed: BrowserParent must declare exactly one mBackgroundColor member.")
expected = """#ifdef XP_IOS
  Maybe<nscolor> mBackgroundColor;
#endif"""
if expected not in header:
    raise SystemExit("Validation failed: mBackgroundColor must be guarded by XP_IOS.")
PY

# Editable iOS text input state is pushed from the content process so UIKit
# does not synchronously wait for a content-process query on every keystroke.
require "patches/widget/PuppetWidget.cpp.patch" 'NotifyNativeTextInputStateChanged(true)'
require "patches/dom/ipc/BrowserChild.cpp.patch" 'SendNativeTextInputStateChanged(state)'
require "patches/dom/ipc/BrowserParent.cpp.patch" 'RecvNativeTextInputStateChanged('
require "patches/dom/ipc/PBrowser.ipdl.patch" 'async NativeTextInputStateChanged(NativeTextInputReply state)'
require "patches/widget/NativeTextInput.h.patch" 'uint64_t mSequence = 0;'
require "patches/widget/uikit/GeckoEditableSupport.mm.patch" 'UsesPushedTextInputState()'
require "patches/widget/uikit/GeckoEditableSupport.mm.patch" 'aUsePushedState ? reply.mSucceeded && reply.mSelectable'
require "engine/firefox/widget/PuppetWidget.cpp" 'NotifyNativeTextInputStateChanged'
require "engine/firefox/dom/ipc/BrowserParent.cpp" 'RecvNativeTextInputStateChanged('
require "engine/firefox/widget/uikit/GeckoEditableSupport.mm" 'Editable content sends its state with each IME notification'
require "engine/firefox/widget/uikit/GeckoEditableSupport.mm" 'LatestTextInputState'

echo "All optimized app and Gecko source checks passed."
