#!/bin/bash
set -euo pipefail

SOURCE_ROOT="${1:?Usage: $0 /path/to/reynard-browser}"
TARGET="$SOURCE_ROOT/engine/firefox/dom/media/platforms/apple/AppleVTDecoder.cpp"

python3 - "$TARGET" <<'PY'
from pathlib import Path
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

# Move callback ownership from the session's raw refcon to sourceFrameRefCon.
callback_start = source.find("static void PlatformCallback(")
if callback_start < 0:
    raise SystemExit("PlatformCallback definition not found")
body_start = source.find("{", callback_start)
marker = "  // Validate our arguments."
marker_pos = source.find(marker, body_start)
if body_start < 0 or marker_pos < 0:
    raise SystemExit("PlatformCallback prefix markers not found")
prefix = source[body_start + 1:marker_pos]
expected_prefix = (
    "\n"
    "  AppleVTDecoder* decoder =\n"
    "      static_cast<AppleVTDecoder*>(decompressionOutputRefCon);\n"
    '  LOGEX(decoder, "AppleVideoDecoder {} status {} flags {}", __func__,\n'
    "        static_cast<int>(status), static_cast<int>(flags));\n\n"
)
if prefix != expected_prefix:
    raise SystemExit(
        "PlatformCallback prefix differs from audited upstream shape; "
        "refusing an unsafe rewrite"
    )
replacement_prefix = (
    "\n"
    "  (void)decompressionOutputRefCon;\n"
    "  UniquePtr<AppleVTDecoder::AppleFrameRef> frameRef(\n"
    "      static_cast<AppleVTDecoder::AppleFrameRef*>(sourceFrameRefCon));\n"
    "  if (!frameRef || !frameRef->decoder) {\n"
    '    NS_WARNING("VideoToolbox callback received no live frame owner");\n'
    "    return;\n"
    "  }\n"
    "  // The per-frame context owns the decoder. Do not dereference the session's\n"
    "  // non-owning callback refcon: callbacks may outlive session invalidation.\n"
    "  AppleVTDecoder* decoder = frameRef->decoder.get();\n"
    '  LOG("AppleVideoDecoder {} status {} flags {}", __func__,\n'
    "      static_cast<int>(status),\n"
    "      static_cast<int>(flags));\n"
)
source = source[:body_start + 1] + replacement_prefix + source[marker_pos:]

replace_once(
    "  VTDecompressionOutputCallbackRecord cb = {PlatformCallback, this};",
    "  VTDecompressionOutputCallbackRecord cb = {PlatformCallback, nullptr};",
    "VideoToolbox callback record",
)

path.write_text(source)
print("Applied exact callback decoder ownership, shutdown, and session-refcon bindings.")
PY
