#!/usr/bin/env python3
"""Apply the guarded iOS AVAudioSession lifecycle redesign after upstream patches."""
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
    match = re.search(signature, source, re.MULTILINE)
    if not match:
        raise SystemExit(f"{label}: function signature not found")
    opening = source.find("{", match.end())
    if opening < 0:
        raise SystemExit(f"{label}: function body not found")
    depth = 0
    quote = None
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
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return match.start(), i + 1, source[opening + 1:i]
        i += 1
    raise SystemExit(f"{label}: unbalanced braces")

def replace_function(source, signature, label, transform):
    start, end, body = function_span(source, signature, label)
    updated = transform(body)
    return source[:start] + source[start: start + (source[start:end].find("{") + 1)] + updated + "}" + source[end:]

# ---- Objective-C++ shared AVAudioSession ownership ----
ios = replace_once(
    ios,
    "#include <map>",
    "#include <map>\\n#include <algorithm>",
    "include algorithm for aggregate requirements",
)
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

configure_and_acquire = r'''static bool cubeb_ios_configure_audio_session_locked(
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

    // Commit ownership only after configuration and activation succeeded.
    sActiveStreams.emplace(aStream, candidate);
    return true;
  }
}

'''
# Replace old activation implementation with configure/acquire API.
ios = replace_function(
    ios,
    r'extern "C" bool cubeb_ios_activate_audio_session\s*\(',
    "cubeb_ios_activate_audio_session",
    lambda body: configure_and_acquire,
)

resume_body = r'''  @synchronized([AVAudioSession class]) {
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
  }'''
ios = replace_function(
    ios,
    r'extern "C" bool cubeb_ios_resume_audio_session\s*\(',
    "cubeb_ios_resume_audio_session",
    lambda body: resume_body,
)

release_body = r'''  @synchronized([AVAudioSession class]) {
    if (!aStream || sActiveStreams.erase(aStream) == 0) {
      return;
    }

    if (sActiveStreams.empty()) {
      AVAudioSession* session = [AVAudioSession sharedInstance];
      NSError* error = nil;
      BOOL deactivated = [session setActive:NO
                                      withOptions:AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation
                                            error:&error];
      if (!deactivated && error) {
        NSLog(@"cubeb: AVAudioSession deactivation failed: %@", error);
      }
      return;
    }

    // Another stream still owns the session: retain activation and update
    // category/mode to the remaining owners' combined requirements.
    cubeb_ios_configure_audio_session_locked(nullptr);
  }'''
ios = replace_function(
    ios,
    r'extern "C" void cubeb_ios_release_audio_session\s*\(',
    "cubeb_ios_release_audio_session",
    lambda body: release_body,
)

# The shared helper is declared before the exported functions that use it.
helper_anchor = "static bool sMediaServicesReset = false;"
ios = replace_once(
    ios,
    helper_anchor,
    helper_anchor + "\n\n" + configure_and_acquire.split("extern \"C\" bool cubeb_ios_configure_audio_session")[0],
    "insert aggregate category helper",
)

# ---- C++ AudioUnit lifecycle ----
# Replace the iOS helper declarations.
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
    "replace iOS session declarations",
)

def edit_setup(body):
    old = """  uint32_t preferred_output_channels =
      has_output(stm) ? stm->output_stream_params.channels : 0;
  if (!cubeb_ios_activate_audio_session(stm, has_input(stm),
                                        has_voice_input(stm),
                                        preferred_output_channels)) {
    LOG("(%p) Could not activate the iOS audio session.", stm);
    return CUBEB_ERROR;
  }"""
    new = """  uint32_t preferred_output_channels =
      has_output(stm) ? stm->output_stream_params.channels : 0;
  if (!cubeb_ios_configure_audio_session(stm, has_input(stm),
                                         has_voice_input(stm),
                                         preferred_output_channels)) {
    LOG("(%p) Could not configure the iOS audio session.", stm);
    return CUBEB_ERROR;
  }"""
    if body.count(old) != 1:
        raise SystemExit("setup: expected one iOS activation block")
    return body.replace(old, new, 1)

cpp = replace_function(
    cpp, r'audiounit_setup_stream\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_setup_stream", edit_setup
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
    if body.count(old) != 1:
        raise SystemExit("start: expected one anonymous activation call")
    body = body.replace(old, new, 1)
    # All error exits after acquisition must roll back ownership. The initial
    # interruption check occurs before the lambda and is intentionally kept.
    marker = "auto fail_after_acquire"
    pos = body.index(marker)
    prefix, suffix = body[:pos], body[pos:]
    suffix = suffix.replace("return CUBEB_ERROR;", "return fail_after_acquire(CUBEB_ERROR);")
    suffix = suffix.replace("return r;", "return fail_after_acquire(r);")
    # The acquire failure itself must not attempt to release an unowned stream.
    return prefix + suffix

cpp = replace_function(
    cpp, r'audiounit_stream_start_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start_internal", edit_start
)

def edit_stop(body):
    # All early-return branches must release this stream before returning.
    body = body.replace(
        "  if (stm->suspended) {\n    stm->suspended = false;\n    return;\n  }",
        "  if (stm->suspended) {\n    stm->suspended = false;\n    cubeb_ios_release_audio_session(stm);\n    return;\n  }",
        1
    )
    body = body.replace(
        "    if (audiounit_unregister_output(stm)) {\n      return;\n    }",
        "    if (audiounit_unregister_output(stm)) {\n      cubeb_ios_release_audio_session(stm);\n      return;\n    }",
        1
    )
    body = body.replace(
        "  if (has_voice_input(stm) && !stm->voice_processing_initialized) {\n    return;\n  }",
        "  if (has_voice_input(stm) && !stm->voice_processing_initialized) {\n    cubeb_ios_release_audio_session(stm);\n    return;\n  }",
        1
    )
    body = body.rstrip() + "\n\n#if TARGET_OS_IPHONE\n  cubeb_ios_release_audio_session(stm);\n#endif\n"
    return body

cpp = replace_function(
    cpp, r'audiounit_stream_stop_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop_internal", edit_stop
)

# Destroy must release both playback and recording streams; stop normally did
# so already, but this is the final idempotent safety net.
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
    "destroy all stream types",
)

# Enumeration is observational and must not mutate AVAudioSession activation.
cpp = replace_once(
    cpp,
    """  if (!cubeb_ios_activate_audio_session(nullptr, type & CUBEB_DEVICE_TYPE_INPUT,
                                        false, 0)) {
    return CUBEB_ERROR;
  }

""",
    "",
    "remove device enumeration activation",
)

# Ensure the old activation API has no remaining references in post-patch C++.
if "cubeb_ios_activate_audio_session" in cpp:
    raise SystemExit("Legacy cubeb_ios_activate_audio_session call remains")

# Write both files only after every guarded transformation has succeeded.
ios_path.write_text(ios)
cpp_path.write_text(cpp)
print("Applied guarded iOS audio-session lifecycle transformations.")
