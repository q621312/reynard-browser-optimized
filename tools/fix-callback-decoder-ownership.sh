#!/bin/bash
set -euo pipefail

SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"
TARGET="$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp"

python3 - "$TARGET" <<'PY'
from pathlib import Path
import re
import sys

path = Path(sys.argv[1])
source = path.read_text()

def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"Expected exactly one {label}; found {count}")
    source = source.replace(old, new, 1)

# Bind each submitted frame context to a strong decoder reference.
replace_once(
    "  return new AppleFrameRef(*aSample);",
    "  return new AppleFrameRef(*aSample, RefPtr<AppleVTDecoder>(this));",
    "CreateAppleFrameRef factory return",
)

# Stop accepting/outputting work before invalidating the VideoToolbox session.
replace_once(
    '  AUTO_PROFILER_LABEL("AppleVTDecoder::ProcessShutdown", MEDIA_PLAYBACK);\n',
    '  AUTO_PROFILER_LABEL("AppleVTDecoder::ProcessShutdown", MEDIA_PLAYBACK);\n'
    '  mIsFlushing = true;\n',
    "ProcessShutdown entry",
)

# Use Apple's documented asynchronous-frame completion barrier before invalidation.
# Per-frame strong ownership remains the fallback if this wait reports an error.
replace_once(
    '    LOG("{}: cleaning up session", __func__);\n'
    '    VTDecompressionSessionInvalidate(mSession);\n',
    '    LOG("{}: cleaning up session", __func__);\n'
    '    nsresult waitRv = WaitForAsynchronousFrames();\n'
    '    if (NS_FAILED(waitRv)) {\n'
    '      LOG("VideoToolbox shutdown wait failed; retaining per-frame ownership");\n'
    '    }\n'
    '    VTDecompressionSessionInvalidate(mSession);\n',
    "ProcessShutdown asynchronous-frame barrier",
)

# Keep the out-of-line definition in sync with AppleVTDecoder.h. Apply this
# after upstream patches so its context is checked against the actual staged source.
replace_once(
    "void AppleVTDecoder::OutputFrame(CVPixelBufferRef aImage,\n"
    "                                 AppleVTDecoder::AppleFrameRef aFrameRef) {",
    "void AppleVTDecoder::OutputFrame(CVPixelBufferRef aImage,\n"
    "                                 const AppleVTDecoder::AppleFrameRef& aFrameRef) {",
    "OutputFrame const-reference definition",
)

# Transform only PlatformCallback. Do not depend on LOG/LOGEX formatting.
callback_start = source.find("static void PlatformCallback(")
if callback_start < 0:
    raise SystemExit("PlatformCallback definition not found")
body_start = source.find("{", callback_start)
body_end = source.find("\n}\n", body_start)
if body_start < 0 or body_end < 0:
    raise SystemExit("PlatformCallback body boundaries not found")
callback = source[callback_start:body_end + 2]

raw_decoder = re.compile(
    r"  AppleVTDecoder\s*\*\s*decoder\s*=\s*"
    r"static_cast<AppleVTDecoder\s*\*>\s*\(\s*"
    r"decompressionOutputRefCon\s*\)\s*;\n"
)
callback, count = raw_decoder.subn(
    "  (void)decompressionOutputRefCon;\n", callback, count=1
)
if count != 1:
    raise SystemExit(
        f"Expected exactly one raw decoder callback refcon cast; found {count}"
    )

# LOGEX(decoder, ...) relies on the raw pointer; preserve its message via LOG.
callback, count = re.subn(r"\bLOGEX\s*\(\s*decoder\s*,", "LOG(", callback, count=1)
if count != 1:
    raise SystemExit(f"Expected exactly one decoder LOGEX call; found {count}")

frame_ref = re.compile(
    r"(  UniquePtr<AppleVTDecoder::AppleFrameRef>\s+frameRef\s*\(\s*"
    r"static_cast<AppleVTDecoder::AppleFrameRef\s*\*>\s*"
    r"\(\s*sourceFrameRefCon\s*\)\s*\)\s*;\n)"
)
owner_guard = (
    "  RefPtr<AppleVTDecoder::AppleFrameRef> frameRef = dont_AddRef(\n"
    "      static_cast<AppleVTDecoder::AppleFrameRef*>(sourceFrameRefCon));\n"
    "  if (!frameRef) {\n"
    '    NS_WARNING("VideoToolbox callback received no frame owner");\n'
    "    return;\n"
    "  }\n"
    "  frameRef->callbackInvoked = true;\n"
    "  if (!frameRef->decoder) {\n"
    '    NS_WARNING("VideoToolbox callback frame has no live decoder");\n'
    "    return;\n"
    "  }\n"
    "  // The per-frame context owns the decoder; never dereference the session's\n"
    "  // non-owning callback refcon after session invalidation.\n"
    "  AppleVTDecoder* decoder = frameRef->decoder.get();\n"
)
callback, count = frame_ref.subn(owner_guard, callback, count=1)
if count != 1:
    raise SystemExit(
        f"Expected exactly one sourceFrameRefCon frame owner; found {count}"
    )

source = source[:callback_start] + callback + source[body_end + 2:]

replace_once(
    "  VTDecompressionOutputCallbackRecord cb = {PlatformCallback, this};",
    "  VTDecompressionOutputCallbackRecord cb = {PlatformCallback, nullptr};",
    "VideoToolbox callback record",
)

path.write_text(source)
print("Applied guarded per-frame decoder ownership and callback lifetime transforms.")
PY
