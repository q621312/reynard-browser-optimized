#!/usr/bin/env python3
"""Static invariants for the iOS cubeb AVAudioSession lifecycle redesign.

Run only after Reynard's upstream iOS libcubeb patches have been applied to
engine/firefox. This is deliberately source-only; it never invokes a compiler.
"""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
ios_path = root / "engine/firefox/media/libcubeb/src/cubeb_audiounit_ios.mm"
cpp_path = root / "engine/firefox/media/libcubeb/src/cubeb_audiounit.cpp"

for path in (ios_path, cpp_path):
    if not path.is_file():
        raise SystemExit(f"Missing post-patch iOS cubeb source: {path}")

ios = ios_path.read_text()
cpp = cpp_path.read_text()
errors = []

def require(condition, message):
    if not condition:
        errors.append(message)

def function_body(source, signature, label):
    """Return a C/C++ function body using balanced-brace scanning."""
    matches = list(re.finditer(signature, source, re.MULTILINE))
    if not matches:
        errors.append(f"Missing function: {label}")
        return ""
    match = None
    opening = -1
    for candidate in matches:
        cursor = candidate.end()
        while cursor < len(source) and source[cursor].isspace():
            cursor += 1
        if cursor < len(source) and source[cursor] == "{":
            match = candidate
            opening = cursor
            break
    if match is None:
        errors.append(f"Missing function definition body: {label}")
        return ""
    depth = 0
    in_string = None
    escaped = False
    line_comment = False
    block_comment = False
    i = opening
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if line_comment:
            if ch == "\n":
                line_comment = False
        elif block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                i += 1
        elif in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
        elif ch == "/" and nxt == "/":
            line_comment = True
            i += 1
        elif ch == "/" and nxt == "*":
            block_comment = True
            i += 1
        elif ch in ('"', "'"):
            in_string = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:i]
        i += 1
    errors.append(f"Unbalanced function body: {label}")
    return ""

release = function_body(
    ios,
    r'extern "C" void cubeb_ios_release_audio_session\s*\(',
    "cubeb_ios_release_audio_session",
)
resume = function_body(
    ios,
    r'extern "C" bool cubeb_ios_resume_audio_session\s*\(',
    "cubeb_ios_resume_audio_session",
)
setup = function_body(
    cpp,
    r'audiounit_setup_stream\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_setup_stream",
)
start = function_body(
    cpp,
    r'audiounit_stream_start_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start_internal",
)
stop = function_body(
    cpp,
    r'audiounit_stream_stop_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop_internal",
)
enumerate_devices = function_body(
    cpp,
    r'audiounit_enumerate_devices\s*\(cubeb \*',
    "audiounit_enumerate_devices",
)

# The registry must cover playback and recording, not recording alone.
require("sActiveStreams" in ios, "No unified sActiveStreams ownership registry")
require("sRecordingStreams" not in ios, "Legacy recording-only registry remains")
require("cubeb_ios_stream_requirements" in ios or "cubeb_ios_active_stream" in ios,
        "Active registry entry does not expose per-stream requirements")

# Setup/configuration and enumeration must never activate AVAudioSession.
require("cubeb_ios_activate_audio_session" not in setup,
        "audiounit_setup_stream still activates AVAudioSession")
require("cubeb_ios_acquire_audio_session" not in setup,
        "audiounit_setup_stream acquires active-stream ownership")
require("cubeb_ios_activate_audio_session" not in enumerate_devices,
        "Device enumeration still activates AVAudioSession")
require("setActive:YES" not in enumerate_devices,
        "Device enumeration directly activates AVAudioSession")

# A successful start must acquire using the actual stream identity.
require("cubeb_ios_acquire_audio_session(stm" in start,
        "Stream start does not acquire ownership using its cubeb_stream identity")
require("cubeb_ios_release_audio_session(stm" in start,
        "Failed-start paths do not visibly roll back stream ownership")

# The common stop path must release, including early-return branches.
require("cubeb_ios_release_audio_session(stm" in stop,
        "Common stop path does not release stream ownership")
require("setActive:NO" in release,
        "Final-owner release does not deactivate AVAudioSession")
require("AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation" in release,
        "Final-owner release does not notify other audio apps")
require("sActiveStreams.empty()" in release,
        "Release does not guard deactivation on the final owner")

# Resume must not reactivate an idle session.
require("sActiveStreams.empty()" in resume,
        "Resume does not check whether logical owners remain")
require("setActive:YES" in resume,
        "Resume no longer restores an owned active session")

# The experimental MixWithOthers category option is intentionally excluded.
require("MixWithOthers" not in ios,
        "Reverted MixWithOthers experiment has been reintroduced")

if errors:
    print("Audio-session lifecycle validation FAILED:")
    for error in errors:
        print(f" - {error}")
    raise SystemExit(1)

print("Audio-session lifecycle static invariants passed (no compilation performed).")
