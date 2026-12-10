#!/usr/bin/env python3
"""Apply guarded iOS AVAudioSession lifecycle changes to post-patch Gecko sources."""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
ios_path = root / "engine/firefox/media/libcubeb/src/cubeb_audiounit_ios.mm"
cpp_path = root / "engine/firefox/media/libcubeb/src/cubeb_audiounit.cpp"
for path in (ios_path, cpp_path):
    if not path.is_file():
        raise SystemExit(f"Missing post-upstream-patch source: {path}")

ios = ios_path.read_text()
cpp = cpp_path.read_text()

def replace_once(source, old, new, label):
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one exact anchor, found {count}")
    return source.replace(old, new, 1)

def function_span(source, signature, label):
    matches = list(re.finditer(signature, source, re.MULTILINE))
    if not matches:
        raise SystemExit(f"{label}: function signature not found")
    match = None
    opening = -1
    for candidate in matches:
        cursor = candidate.end()
        # Some patterns intentionally match only the function name and opening
        # parenthesis (the iOS extern-C helpers); others match the full signature.
        # Consume the remaining parameter list before looking for the body.
        paren_depth = 1 if candidate.group(0).rstrip().endswith("(") else 0
        while cursor < len(source) and paren_depth:
            ch = source[cursor]
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth -= 1
            cursor += 1
        if paren_depth:
            continue
        while cursor < len(source) and source[cursor].isspace():
            cursor += 1
        if cursor < len(source) and source[cursor] == "{":
            match = candidate
            opening = cursor
            break
    if match is None:
        raise SystemExit(f"{label}: no function definition body found (prototype may exist)")
    brace_stack = []
    quote = None
    escaped = False
    line_comment = False
    block_comment = False
    i = opening
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if line_comment:
            # A backslash-newline keeps a // comment active in C/C++.
            if ch == "\n" and (i == 0 or source[i - 1] != "\\"):
                line_comment = False
        elif block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                i += 1
        elif quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
        elif ch == "/" and nxt == "/":
            line_comment = True
            i += 1
        elif ch == "/" and nxt == "*":
            block_comment = True
            i += 1
        elif ch == "R" and nxt == '"':
            # C++ raw string literals may contain braces and comment markers.
            delimiter_end = source.find("(", i + 2)
            if delimiter_end == -1 or delimiter_end - (i + 2) > 16:
                i += 1
                continue
            delimiter = source[i + 2:delimiter_end]
            terminator = ")" + delimiter + '"'
            literal_end = source.find(terminator, delimiter_end + 1)
            if literal_end == -1:
                raise SystemExit(f"{label}: unterminated C++ raw string literal")
            i = literal_end + len(terminator)
            continue
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            brace_stack.append(i)
        elif ch == "}":
            if not brace_stack:
                raise SystemExit(f"{label}: unexpected closing brace at line {source.count(chr(10), 0, i) + 1}")
            brace_stack.pop()
            if not brace_stack:
                return match.start(), i + 1
        i += 1
    opening_line = source.count("\n", 0, opening) + 1
    unmatched = [
        {"line": source.count("\n", 0, pos) + 1,
         "context": source[max(0, pos - 70):min(len(source), pos + 100)]}
        for pos in brace_stack[-12:]
    ]
    function_line = source.count("\n", 0, match.start()) + 1
    raise SystemExit(
        f"{label}: unbalanced braces (function_line={function_line}, "
        f"opening_line={opening_line}, unmatched_open_braces={len(brace_stack)}, "
        f"quote={quote!r}, line_comment={line_comment}, "
        f"block_comment={block_comment}); unmatched={unmatched!r}"
    )

def replace_function(source, signature, label, new_function):
    start, end = function_span(source, signature, label)
    return source[:start] + new_function + source[end:]

# iOS registry stores every active stream, not only recording streams.
ios = replace_once(ios, "#include <map>", "#include <map>\n#include <algorithm>",
                   "include algorithm")
ios = replace_once(
    ios,
    "static std::map<void*, bool> sRecordingStreams;",
    """struct cubeb_ios_stream_requirements {
  bool recording;
  bool voice_processing;
  uint32_t preferred_output_channels;
};

static std::map<void*, cubeb_ios_stream_requirements> sActiveStreams;""",
    "replace recording-only registry",
)

session_api = r'''static bool cubeb_ios_configure_audio_session_locked(
    const cubeb_ios_stream_requirements* aCandidate) {
  bool recording = false;
  bool voiceProcessing = false;
  uint32_t preferredOutputChannels = 0;

  auto include = [&](const cubeb_ios_stream_requirements& requirements) {
    recording = recording || requirements.recording;
    voiceProcessing = voiceProcessing || requirements.voice_processing;
    preferredOutputChannels =
        std::max(preferredOutputChannels,
                 requirements.preferred_output_channels);
  };

  for (const auto& entry : sActiveStreams) {
    include(entry.second);
  }
  if (aCandidate) {
    include(*aCandidate);
  }

  AVAudioSession* session = [AVAudioSession sharedInstance];
  NSString* category = AVAudioSessionCategoryPlayback;
  NSString* mode = AVAudioSessionModeMoviePlayback;
  AVAudioSessionCategoryOptions options = 0;
  if (recording) {
    category = AVAudioSessionCategoryPlayAndRecord;
    mode = voiceProcessing ? AVAudioSessionModeVideoChat
                           : AVAudioSessionModeDefault;
    options = AVAudioSessionCategoryOptionDefaultToSpeaker |
              AVAudioSessionCategoryOptionAllowBluetoothHFP |
              AVAudioSessionCategoryOptionAllowBluetoothA2DP |
              AVAudioSessionCategoryOptionAllowAirPlay;
  }

  if (sMediaServicesReset || ![session.category isEqualToString:category] ||
      ![session.mode isEqualToString:mode] ||
      session.categoryOptions != options) {
    if (![session setCategory:category mode:mode options:options error:nil]) {
      return false;
    }
  }

  if (preferredOutputChannels && session.maximumOutputNumberOfChannels > 0) {
    NSInteger channels = MIN(static_cast<NSInteger>(preferredOutputChannels),
                             session.maximumOutputNumberOfChannels);
    if (channels > 0 && session.preferredOutputNumberOfChannels != channels) {
      [session setPreferredOutputNumberOfChannels:channels error:nil];
    }
  }
  return true;
}

extern "C" bool cubeb_ios_configure_audio_session(
    void* aStream, bool aRecording, bool aVoiceProcessing,
    uint32_t aPreferredOutputChannels) {
  @synchronized([AVAudioSession class]) {
    cubeb_ios_stream_requirements candidate = {
        aRecording, aVoiceProcessing, aPreferredOutputChannels};
    return cubeb_ios_configure_audio_session_locked(
        aStream ? &candidate : nullptr);
  }
}

extern "C" bool cubeb_ios_acquire_audio_session(
    void* aStream, bool aRecording, bool aVoiceProcessing,
    uint32_t aPreferredOutputChannels) {
  if (!aStream) {
    return false;
  }
  @synchronized([AVAudioSession class]) {
    auto existing = sActiveStreams.find(aStream);
    if (existing != sActiveStreams.end()) {
      return cubeb_ios_configure_audio_session_locked(nullptr);
    }

    cubeb_ios_stream_requirements candidate = {
        aRecording, aVoiceProcessing, aPreferredOutputChannels};
    if (!cubeb_ios_configure_audio_session_locked(&candidate)) {
      return false;
    }
    if (sAudioSessionInterrupted || sMediaServicesReset) {
      return false;
    }
    if (![[AVAudioSession sharedInstance] setActive:YES error:nil]) {
      return false;
    }

    // Commit stream ownership only after activation succeeds.
    sActiveStreams.emplace(aStream, candidate);
    return true;
  }
}'''

ios = replace_function(
    ios,
    r'extern "C" bool cubeb_ios_activate_audio_session\s*\(',
    "legacy activation helper",
    session_api,
)

resume_function = r'''extern "C" bool cubeb_ios_resume_audio_session(void) {
  @synchronized([AVAudioSession class]) {
    if (sActiveStreams.empty()) {
      sAudioSessionInterrupted = false;
      sMediaServicesReset = false;
      return true;
    }

    if (!cubeb_ios_configure_audio_session_locked(nullptr)) {
      return false;
    }
    if (![[AVAudioSession sharedInstance] setActive:YES error:nil]) {
      return false;
    }

    sAudioSessionInterrupted = false;
    sMediaServicesReset = false;
    return true;
  }
}'''
ios = replace_function(
    ios, r'extern "C" bool cubeb_ios_resume_audio_session\s*\(',
    "resume helper", resume_function
)

release_function = r'''extern "C" void cubeb_ios_release_audio_session(void* aStream) {
  @synchronized([AVAudioSession class]) {
    if (!aStream || sActiveStreams.erase(aStream) == 0) {
      return;
    }

    if (sActiveStreams.empty()) {
      AVAudioSession* session = [AVAudioSession sharedInstance];
      NSError* error = nil;
      BOOL deactivated = [session
          setActive:NO
        withOptions:AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation
              error:&error];
      if (!deactivated && error) {
        NSLog(@"cubeb: AVAudioSession deactivation failed: %@", error);
      }
      return;
    }

    // Do not deactivate while any other stream still owns the session.
    cubeb_ios_configure_audio_session_locked(nullptr);
  }
}'''
ios = replace_function(
    ios, r'extern "C" void cubeb_ios_release_audio_session\s*\(',
    "release helper", release_function
)

# Update the C++ declarations and split setup/configure from start/acquire.
cpp = replace_once(
    cpp,
    """extern "C" bool cubeb_ios_activate_audio_session(
    void * aStream, bool aRecording, bool aVoiceProcessing,
    uint32_t aPreferredOutputChannels);""",
    """extern "C" bool cubeb_ios_configure_audio_session(
    void * aStream, bool aRecording, bool aVoiceProcessing,
    uint32_t aPreferredOutputChannels);
extern "C" bool cubeb_ios_acquire_audio_session(
    void * aStream, bool aRecording, bool aVoiceProcessing,
    uint32_t aPreferredOutputChannels);""",
    "replace C++ helper declarations",
)

def edit_setup(body):
    old = """  if (!cubeb_ios_activate_audio_session(stm, has_input(stm),
                                        has_voice_input(stm),
                                        preferred_output_channels)) {
    LOG("(%p) Could not activate the iOS audio session.", stm);
    return CUBEB_ERROR;
  }"""
    new = """  if (!cubeb_ios_configure_audio_session(stm, has_input(stm),
                                         has_voice_input(stm),
                                         preferred_output_channels)) {
    LOG("(%p) Could not configure the iOS audio session.", stm);
    return CUBEB_ERROR;
  }"""
    return replace_once(body, old, new, "setup activation-to-configuration")

cpp = replace_function(
    cpp, r'audiounit_setup_stream\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_setup_stream", lambda body: edit_setup(body)
)

def edit_start(body):
    old = """  if (!cubeb_ios_activate_audio_session(nullptr, false, false, 0)) {
    return CUBEB_ERROR;
  }"""
    new = """  uint32_t preferred_output_channels =
      has_output(stm) ? stm->output_stream_params.channels : 0;
  if (!cubeb_ios_acquire_audio_session(stm, has_input(stm),
                                       has_voice_input(stm),
                                       preferred_output_channels)) {
    return CUBEB_ERROR;
  }
  auto fail_after_acquire = [&](int error) {
    cubeb_ios_release_audio_session(stm);
    return error;
  };"""
    body = replace_once(body, old, new, "start acquire by stream identity")
    marker = "auto fail_after_acquire"
    pos = body.index(marker)
    prefix, suffix = body[:pos], body[pos:]
    suffix = suffix.replace("return CUBEB_ERROR;", "return fail_after_acquire(CUBEB_ERROR);")
    suffix = suffix.replace("return r;", "return fail_after_acquire(r);")
    return prefix + suffix

cpp = replace_function(
    cpp, r'audiounit_stream_start_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start_internal", edit_start
)

def edit_stop(body):
    branches = [
        (
            "  if (stm->suspended) {\n    stm->suspended = false;\n    return;\n  }",
            "  if (stm->suspended) {\n    stm->suspended = false;\n    cubeb_ios_release_audio_session(stm);\n    return;\n  }",
            "suspended early return",
        ),
        (
            "    if (audiounit_unregister_output(stm)) {\n      return;\n    }",
            "    if (audiounit_unregister_output(stm)) {\n      cubeb_ios_release_audio_session(stm);\n      return;\n    }",
            "shared-output early return",
        ),
        (
            "  if (has_voice_input(stm) && !stm->voice_processing_initialized) {\n    return;\n  }",
            "  if (has_voice_input(stm) && !stm->voice_processing_initialized) {\n    cubeb_ios_release_audio_session(stm);\n    return;\n  }",
            "voice-processing early return",
        ),
    ]
    for old, new, label in branches:
        body = replace_once(body, old, new, label)
    return body.rstrip() + "\n\n#if TARGET_OS_IPHONE\n  cubeb_ios_release_audio_session(stm);\n#endif\n"

cpp = replace_function(
    cpp, r'audiounit_stream_stop_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop_internal", edit_stop
)

# Destroy is an idempotent last-resort release for playback and capture alike.
cpp = replace_once(
    cpp,
    """#if TARGET_OS_IPHONE
  if (has_input(stm)) {
    cubeb_ios_release_audio_session(stm);
  }
#endif""",
    """#if TARGET_OS_IPHONE
  cubeb_ios_release_audio_session(stm);
#endif""",
    "destroy release for all streams",
)

# Enumeration reads device information but must not activate AVAudioSession.
cpp = replace_once(
    cpp,
    """  if (!cubeb_ios_activate_audio_session(nullptr, type & CUBEB_DEVICE_TYPE_INPUT,
                                        false, 0)) {
    return CUBEB_ERROR;
  }

""",
    "",
    "remove activation from device enumeration",
)

if "cubeb_ios_activate_audio_session" in cpp or "sRecordingStreams" in ios:
    raise SystemExit("Legacy audio-session activation/recording-only registry remains")

# Persist only after all transformations have passed their exact-match guards.
ios_path.write_text(ios)
cpp_path.write_text(cpp)
print("Applied guarded iOS audio-session lifecycle transformations.")
