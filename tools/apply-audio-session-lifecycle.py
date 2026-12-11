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
    # Parse only the iOS-active side of conditional compilation. Counting both
    # sides of #if/#else creates artificial unmatched braces in this function.
    pp_active = True
    pp_stack = []

    def evaluate_ios_condition(kind, expression):
        expression = re.sub(r"/\*.*?\*/", "", expression)
        expression = expression.split("//", 1)[0].strip()
        if kind == "ifdef":
            if expression == "TARGET_OS_IPHONE":
                return True
            raise SystemExit(f"{label}: unsupported #ifdef condition in iOS source: {expression!r}")
        if kind == "ifndef":
            if expression == "TARGET_OS_IPHONE":
                return False
            raise SystemExit(f"{label}: unsupported #ifndef condition in iOS source: {expression!r}")
        normalized = re.sub(
            r"defined\s*\(\s*TARGET_OS_IPHONE\s*\)", "TARGET_OS_IPHONE", expression
        )
        if normalized in ("TARGET_OS_IPHONE", "1"):
            return True
        if normalized in ("!TARGET_OS_IPHONE", "0"):
            return False
        raise SystemExit(
            f"{label}: unsupported #if expression in iOS source: {expression!r}"
        )

    i = opening
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""

        # Conditional directives are recognized only at physical line starts,
        # outside comments and literals. Inactive branches are masked from the
        # brace lexer while preserving every source offset and line number.
        at_line_start = i == 0 or source[i - 1] == "\n"
        if at_line_start and not quote and not line_comment and not block_comment:
            line_end = source.find("\n", i)
            if line_end == -1:
                line_end = len(source)
            line = source[i:line_end]
            directive = re.match(
                r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|else|endif)\b(.*)$",
                line,
            )
            if directive:
                kind, expression = directive.group(1), directive.group(2).strip()
                if kind in ("if", "ifdef", "ifndef"):
                    parent_active = pp_active
                    condition = (
                        evaluate_ios_condition(kind, expression)
                        if parent_active else False
                    )
                    pp_stack.append({
                        "parent_active": parent_active,
                        "branch_taken": condition,
                        "else_seen": False,
                    })
                    pp_active = parent_active and condition
                elif kind == "elif":
                    if not pp_stack or pp_stack[-1]["else_seen"]:
                        raise SystemExit(f"{label}: malformed #elif in function body")
                    frame = pp_stack[-1]
                    condition = (
                        evaluate_ios_condition("if", expression)
                        if frame["parent_active"] and not frame["branch_taken"]
                        else False
                    )
                    pp_active = frame["parent_active"] and not frame["branch_taken"] and condition
                    frame["branch_taken"] = frame["branch_taken"] or condition
                elif kind == "else":
                    if not pp_stack or pp_stack[-1]["else_seen"]:
                        raise SystemExit(f"{label}: malformed #else in function body")
                    frame = pp_stack[-1]
                    frame["else_seen"] = True
                    pp_active = frame["parent_active"] and not frame["branch_taken"]
                    frame["branch_taken"] = True
                else:  # endif
                    if not pp_stack:
                        raise SystemExit(f"{label}: unmatched #endif in function body")
                    frame = pp_stack.pop()
                    pp_active = frame["parent_active"]
                i = line_end
                continue

        if not pp_active:
            i += 1
            continue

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
                if pp_stack:
                    raise SystemExit(f"{label}: unterminated preprocessor conditional in function body")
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
    original_function = source[start:end]
    replacement = (
        new_function(original_function) if callable(new_function) else new_function
    )
    if not isinstance(replacement, str):
        raise SystemExit(f"{label}: replacement must be a string, got {type(replacement).__name__}")
    return source[:start] + replacement + source[end:]

def insert_function_entry(function, insertion, label):
    opening = function.find("{")
    if opening < 0:
        raise SystemExit(f"{label}: function opening brace not found")
    if insertion.strip() in function[opening + 1:opening + 1 + len(insertion) + 32]:
        return function
    return function[:opening + 1] + "\n" + insertion + function[opening + 1:]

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

static std::map<void*, cubeb_ios_stream_requirements> sActiveStreams;
// Streams temporarily stopped for route rebuilding retain their process-wide
// requirements until their AudioUnits have either restarted or failed.
static std::map<void*, cubeb_ios_stream_requirements> sReconfiguringStreams;
// A failed final-owner deactivation remains pending until a later lifecycle
// operation retries it or a new owner successfully activates the session.
static bool sAudioSessionDeactivationPending = false;""",
    "replace recording-only registry",
)

session_api = r'''static bool cubeb_ios_deactivate_audio_session_if_unowned_locked(void) {
  if (!sActiveStreams.empty() || !sReconfiguringStreams.empty()) {
    return false;
  }
  AVAudioSession* session = [AVAudioSession sharedInstance];
  NSError* error = nil;
  BOOL deactivated = [session
      setActive:NO
    withOptions:AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation
          error:&error];
  sAudioSessionDeactivationPending = !deactivated;
  if (!deactivated) {
    NSLog(@"cubeb: AVAudioSession deactivation remains pending: %@", error);
  }
  return deactivated;
}

static bool cubeb_ios_configure_audio_session_locked(
    const cubeb_ios_stream_requirements* aCandidate) {
  bool recording = false;
  bool voiceProcessing = false;
  auto include = [&](const cubeb_ios_stream_requirements& requirements) {
    recording = recording || requirements.recording;
    voiceProcessing = voiceProcessing || requirements.voice_processing;
  };

  for (const auto& entry : sActiveStreams) {
    include(entry.second);
  }
  for (const auto& entry : sReconfiguringStreams) {
    include(entry.second);
  }
  if (aCandidate) {
    include(*aCandidate);
  }

  AVAudioSession* session = [AVAudioSession sharedInstance];
  NSString* category = AVAudioSessionCategoryPlayback;
  NSString* mode = AVAudioSessionModeMoviePlayback;
  // Web playback must not take exclusive audio focus from another app.
  // MixWithOthers is intentional: background music should continue while
  // Gecko plays a live stream or other web audio.
  AVAudioSessionCategoryOptions options =
      AVAudioSessionCategoryOptionMixWithOthers;
  if (recording) {
    category = AVAudioSessionCategoryPlayAndRecord;
    mode = voiceProcessing ? AVAudioSessionModeVideoChat
                           : AVAudioSessionModeDefault;
    options = AVAudioSessionCategoryOptionDefaultToSpeaker |
              AVAudioSessionCategoryOptionAllowBluetoothHFP |
              AVAudioSessionCategoryOptionAllowBluetoothA2DP |
              AVAudioSessionCategoryOptionAllowAirPlay |
              AVAudioSessionCategoryOptionMixWithOthers;
  }

  if (sMediaServicesReset || ![session.category isEqualToString:category] ||
      ![session.mode isEqualToString:mode] ||
      session.categoryOptions != options) {
    NSError* categoryError = nil;
    if (![session setCategory:category mode:mode options:options
                        error:&categoryError]) {
      NSLog(@"cubeb: AVAudioSession category configuration failed: %@",
            categoryError);
      return false;
    }
  }

  return true;
}

// AVAudioSession requires preferred output-channel requests to happen only
// after category/mode configuration and session activation. A zero stream
// requirement means "follow the current route", not a request to pass zero
// (Apple rejects channel counts below one). Use the current route's actual
// channel count to replace any stale explicit preference left by a departing
// stream; this is the closest supported reset without inventing a zero request.
static bool cubeb_ios_configure_preferred_output_channels_locked(
    const cubeb_ios_stream_requirements* aCandidate) {
  uint32_t preferredOutputChannels = 0;
  auto include = [&](const cubeb_ios_stream_requirements& requirements) {
    preferredOutputChannels =
        std::max(preferredOutputChannels,
                 requirements.preferred_output_channels);
  };
  for (const auto& entry : sActiveStreams) {
    include(entry.second);
  }
  for (const auto& entry : sReconfiguringStreams) {
    include(entry.second);
  }
  if (aCandidate) {
    include(*aCandidate);
  }

  AVAudioSession* session = [AVAudioSession sharedInstance];
  NSInteger maximumChannels = session.maximumOutputNumberOfChannels;
  if (maximumChannels <= 0) {
    return true;
  }
  NSInteger channels = preferredOutputChannels
      ? MIN(static_cast<NSInteger>(preferredOutputChannels), maximumChannels)
      : session.outputNumberOfChannels;
  if (channels <= 0 || channels > maximumChannels ||
      session.preferredOutputNumberOfChannels == channels) {
    return true;
  }

  NSError* channelError = nil;
  if (![session setPreferredOutputNumberOfChannels:channels
                                              error:&channelError]) {
    NSLog(@"cubeb: preferred output channel configuration failed: %@",
          channelError);
    return false;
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
    // Do not mutate the process-wide category while the session is known to
    // be interrupted or its media services are being rebuilt.
    if (sAudioSessionInterrupted || sMediaServicesReset) {
      return false;
    }

    auto existing = sActiveStreams.find(aStream);
    if (existing != sActiveStreams.end()) {
      // The outer start transaction already acquired and configured this
      // exact stream before route comparison/rebuild. The internal start path
      // is nested under the same process-wide recursive transaction guard;
      // repeating process-wide category/channel setters here adds work and
      // creates another failure point without changing the owned requirements.
      return true;
    }

    // Route reinitialization calls the ordinary internal start path while
    // its original lease is deliberately parked in the reconfiguring map.
    // Reuse that pending ownership instead of creating a second active lease.
    auto pending = sReconfiguringStreams.find(aStream);
    if (pending != sReconfiguringStreams.end()) {
      if (!cubeb_ios_configure_audio_session_locked(nullptr)) {
        NSLog(@"cubeb: could not restore policy for a stream restarting during route reconfiguration");
        return false;
      }
      NSError* pendingActivationError = nil;
      if (![[AVAudioSession sharedInstance]
              setActive:YES error:&pendingActivationError]) {
        NSLog(@"cubeb: AVAudioSession activation failed while restarting a reconfiguring stream: %@",
              pendingActivationError);
        return false;
      }
      sAudioSessionDeactivationPending = false;
      if (!cubeb_ios_configure_preferred_output_channels_locked(nullptr)) {
        NSLog(@"cubeb: could not restore preferred output channels for a restarting stream");
        return false;
      }
      return true;
    }

    cubeb_ios_stream_requirements candidate = {
        aRecording, aVoiceProcessing, aPreferredOutputChannels};
    if (!cubeb_ios_configure_audio_session_locked(&candidate)) {
      // The candidate may have partially changed category/options before a
      // later channel-policy call failed. Restore the policy for current
      // owners rather than leaving an unowned candidate configuration behind.
      if (!cubeb_ios_configure_audio_session_locked(nullptr)) {
        NSLog(@"cubeb: failed to restore audio-session policy after configuration rollback");
      }
      return false;
    }

    NSError* activationError = nil;
    if (![[AVAudioSession sharedInstance] setActive:YES error:&activationError]) {
      NSLog(@"cubeb: AVAudioSession activation failed: %@", activationError);
      // The candidate is not a lease until activation succeeds. Roll back
      // to the aggregate requirements of streams that already own the session.
      if (!cubeb_ios_configure_audio_session_locked(nullptr)) {
        NSLog(@"cubeb: failed to restore audio-session policy after acquire rollback");
      }
      return false;
    }

    if (!cubeb_ios_configure_preferred_output_channels_locked(&candidate)) {
      NSLog(@"cubeb: preferred output channel configuration failed during acquire; rolling back candidate policy");
      if (sActiveStreams.empty() && sReconfiguringStreams.empty()) {
        // Activation succeeded but the candidate never acquired a lease.
        // Do not leave an ownerless AVAudioSession active after rollback.
        if (!cubeb_ios_deactivate_audio_session_if_unowned_locked()) {
          NSLog(@"cubeb: failed to deactivate the ownerless session after channel rollback");
        }
      } else if (!cubeb_ios_configure_audio_session_locked(nullptr) ||
                 !cubeb_ios_configure_preferred_output_channels_locked(nullptr)) {
        NSLog(@"cubeb: failed to restore existing owners' audio policy after channel rollback");
      }
      return false;
    }

    sAudioSessionDeactivationPending = false;
    // Commit stream ownership only after activation and channel policy succeed.
    sActiveStreams.emplace(aStream, candidate);
    return true;
  }
}

extern "C" bool cubeb_ios_begin_audio_session_reconfiguration(void* aStream) {
  if (!aStream) {
    return false;
  }
  @synchronized([AVAudioSession class]) {
    // A stream identity must own exactly one lease state. Reject duplicate
    // begin calls instead of overwriting a pending snapshot or creating an
    // active/reconfiguring overlap that could be released out of order.
    if (sReconfiguringStreams.find(aStream) != sReconfiguringStreams.end()) {
      NSLog(@"cubeb: duplicate audio-session reconfiguration begin for %p",
            aStream);
      return false;
    }
    auto active = sActiveStreams.find(aStream);
    if (active == sActiveStreams.end()) {
      return false;
    }
    auto inserted = sReconfiguringStreams.emplace(aStream, active->second);
    if (!inserted.second) {
      return false;
    }
    sActiveStreams.erase(active);
    return true;
  }
}

extern "C" bool cubeb_ios_end_audio_session_reconfiguration(
    void* aStream, bool aRebuildSucceeded) {
  if (!aStream) {
    return false;
  }
  @synchronized([AVAudioSession class]) {
    auto pending = sReconfiguringStreams.find(aStream);
    if (pending == sReconfiguringStreams.end()) {
      return false;
    }

    if (aRebuildSucceeded) {
      // Restore the lease before recomputing the aggregate process policy.
      // Do not overwrite an active entry: that would hide a duplicate lease
      // state and make a later release/rebuild order-dependent.
      auto restored = sActiveStreams.emplace(aStream, pending->second);
      if (!restored.second) {
        // The active lease remains authoritative. Retire the duplicate
        // pending snapshot so it cannot keep the process session alive after
        // this failed rebuild completion.
        NSLog(@"cubeb: refusing to restore a pending audio-session lease over an active lease for %p",
              aStream);
        sReconfiguringStreams.erase(pending);
        if (!cubeb_ios_configure_audio_session_locked(nullptr)) {
          NSLog(@"cubeb: failed to reapply audio-session policy after discarding a duplicate pending lease");
        }
        return false;
      }
    }
    sReconfiguringStreams.erase(pending);

    if (sActiveStreams.empty() && sReconfiguringStreams.empty()) {
      return cubeb_ios_deactivate_audio_session_if_unowned_locked();
    }

    if (cubeb_ios_configure_audio_session_locked(nullptr) &&
        cubeb_ios_configure_preferred_output_channels_locked(nullptr)) {
      return true;
    }

    // A failed policy update must not leave the just-rebuilt stream recorded
    // as a healthy lease. Remove it and make a best-effort pass for survivors.
    if (aRebuildSucceeded) {
      sActiveStreams.erase(aStream);
      if (sActiveStreams.empty() && sReconfiguringStreams.empty()) {
        cubeb_ios_deactivate_audio_session_if_unowned_locked();
      } else if (!cubeb_ios_configure_audio_session_locked(nullptr) ||
                 !cubeb_ios_configure_preferred_output_channels_locked(nullptr)) {
        NSLog(@"cubeb: failed to restore surviving owners' policy after reconfiguration rollback");
      }
    }
    return false;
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
    // A stream may be temporarily absent from the active registry while
    // its context queue rebuilds the AudioUnit. Those leases still require
    // the process-wide category and route to remain configured and active.
    if (sActiveStreams.empty() && sReconfiguringStreams.empty()) {
      sAudioSessionInterrupted = false;
      sMediaServicesReset = false;
      if (sAudioSessionDeactivationPending) {
        return cubeb_ios_deactivate_audio_session_if_unowned_locked();
      }
      return true;
    }

    if (!cubeb_ios_configure_audio_session_locked(nullptr)) {
      return false;
    }
    if (![[AVAudioSession sharedInstance] setActive:YES error:nil]) {
      return false;
    }
    if (!cubeb_ios_configure_preferred_output_channels_locked(nullptr)) {
      return false;
    }
    sAudioSessionDeactivationPending = false;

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
    if (!aStream) {
      return;
    }
    // Destruction and failed rebuilds are terminal for this stream identity.
    // Remove either kind of lease so a destroy racing with route rebuilding
    // cannot strand a process-wide AVAudioSession owner.
    const bool removedActive = sActiveStreams.erase(aStream) != 0;
    const bool removedReconfiguring = sReconfiguringStreams.erase(aStream) != 0;
    if (!removedActive && !removedReconfiguring) {
      if (sAudioSessionDeactivationPending) {
        cubeb_ios_deactivate_audio_session_if_unowned_locked();
      }
      return;
    }

    // Keep AVAudioSession active until every other in-flight stream has
    // either restarted, failed, or been destroyed.
    if (sActiveStreams.empty() && sReconfiguringStreams.empty()) {
      cubeb_ios_deactivate_audio_session_if_unowned_locked();
      return;
    }

    // Do not deactivate while any other stream still owns the session.
    if (!cubeb_ios_configure_audio_session_locked(nullptr) ||
        !cubeb_ios_configure_preferred_output_channels_locked(nullptr)) {
      NSLog(@"cubeb: failed to recompute aggregate category/channel policy after release");
    }
  }
}'''
ios = replace_function(
    ios, r'extern "C" void cubeb_ios_release_audio_session\s*\(',
    "release helper", release_function
)

def serialize_preferred_input(function):
    opening = function.find("{")
    closing = function.rfind("}")
    if opening < 0 or closing <= opening:
        raise SystemExit("preferred-input helper has no complete function body")
    inner = function[opening + 1:closing]
    if "@synchronized([AVAudioSession class])" in inner:
        old_guard = """    if (!sActiveStreams.empty() && ![currentUID isEqualToString:targetUID]) {"""
        new_guard = """    if ((!sActiveStreams.empty() || !sReconfiguringStreams.empty()) &&
        ![currentUID isEqualToString:targetUID]) {"""
        if inner.count(new_guard) == 1:
            return function
        if inner.count(old_guard) != 1:
            raise SystemExit("preferred-input helper has an unexpected synchronized policy")
        inner = inner.replace(old_guard, new_guard, 1)
        return function[:opening + 1] + inner + function[closing:]
    old_policy = """    NSString* targetUID = cubeb_ios_uid_for_token(token);
    AVAudioSessionPortDescription* preferredInput = nil;"""
    new_policy = """    // A null token means system-selected input, not a request to clear
    // another stream's process-wide preferred route.
    if (token == 0) {
      return true;
    }
    NSString* targetUID = cubeb_ios_uid_for_token(token);
    if (!targetUID.length) {
      return false;
    }
    // AVAudioSession is process-wide. Do not silently move a route while
    // another cubeb stream owns it; a process-wide rebuild transaction is
    // required before changing an in-use input route.
    NSString* currentUID = session.preferredInput.UID;
    if (!currentUID.length) {
      currentUID = session.currentRoute.inputs.firstObject.UID;
    }
    if ((!sActiveStreams.empty() || !sReconfiguringStreams.empty()) &&
        ![currentUID isEqualToString:targetUID]) {
      return false;
    }
    AVAudioSessionPortDescription* preferredInput = nil;"""
    if inner.count(old_policy) != 1:
        raise SystemExit("preferred-input policy anchor must occur exactly once")
    inner = inner.replace(old_policy, new_policy, 1)
    indented = "\n".join(
        ("  " + line if line else line) for line in inner.strip("\n").split("\n")
    )
    return (
        function[:opening + 1]
        + "\n  @synchronized([AVAudioSession class]) {\n"
        + indented
        + "\n  }\n"
        + function[closing:]
    )

ios = replace_function(
    ios, r'extern "C" bool cubeb_ios_set_preferred_input\s*\(',
    "preferred-input helper", serialize_preferred_input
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
    uint32_t aPreferredOutputChannels);
extern "C" bool cubeb_ios_begin_audio_session_reconfiguration(void * aStream);
extern "C" bool cubeb_ios_end_audio_session_reconfiguration(
    void * aStream, bool aRebuildSucceeded);""",
    "replace C++ helper declarations",
)

def edit_setup(body):
    old = """  if (!cubeb_ios_activate_audio_session(stm, has_input(stm),
                                        has_voice_input(stm),
                                        preferred_output_channels)) {
    LOG("(%p) Could not activate the iOS audio session.", stm);
    return CUBEB_ERROR;
  }"""
    if old not in body:
        raise SystemExit("setup activation anchor not found")
    # Setup also rebuilds stopped streams during route changes. It must not
    # mutate process-wide AVAudioSession state or let an inactive capture
    # stream change the category used by active playback.
    new = """  // Stream setup may run for stopped streams during route-change
  // reconfiguration. Do not mutate the process-wide AVAudioSession here:
  // ownership and category selection belong to the start transaction.
  // The AudioUnit is configured against the observed route; start acquires
  // the session immediately before starting the units.
"""
    return replace_once(body, old, new, "remove session mutation from setup")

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
    if (!stm->ios_session_stop_failed.load()) {
      cubeb_ios_release_audio_session(stm);
    } else {
      LOG("(%p) retaining AVAudioSession lease because an AudioUnit stop failed during start rollback",
          stm);
    }
    return error;
  };"""
    marker = "__CUBEB_IOS_ACQUIRE_INSERTION__"
    body = replace_once(body, old, marker, "start acquire by stream identity")
    pos = body.index(marker)
    prefix, suffix = body[:pos], body[pos + len(marker):]

    # Roll back an input unit that started successfully if a later output start
    # fails. Also unwind voice-processing initialization on failed starts.
    old_input_failure = """  if (stm->input_unit != NULL) {
    r = AudioOutputUnitStart(stm->input_unit);
    if (r != noErr) {
      LOG("AudioOutputUnitStart (input) rv=%d", r);
#if TARGET_OS_IPHONE
      audiounit_restore_output(stm);
#endif
      return CUBEB_ERROR;
    }
  }"""
    new_input_failure = """  if (stm->input_unit != NULL) {
    r = AudioOutputUnitStart(stm->input_unit);
    if (r != noErr) {
      LOG("AudioOutputUnitStart (input) rv=%d", r);
#if TARGET_OS_IPHONE
      audiounit_restore_output(stm);
      if (stm->voice_processing_initialized) {
        OSStatus uninitialize_result = AudioUnitUninitialize(stm->input_unit);
        if (uninitialize_result == noErr) {
          stm->voice_processing_initialized = false;
        } else {
          LOG("AudioUnitUninitialize/input rollback rv=%d", uninitialize_result);
        }
      }
#endif
      return CUBEB_ERROR;
    }
  }"""
    suffix = replace_once(
        suffix, old_input_failure, new_input_failure,
        "input-start failure rollback"
    )

    old_output_failure = """#if TARGET_OS_IPHONE
  if (stm->output_unit != NULL && stm->output_unit != stm->input_unit) {
#else
  if (stm->output_unit != NULL) {
#endif
    r = AudioOutputUnitStart(stm->output_unit);
    if (r != noErr) {
      LOG("AudioOutputUnitStart (output) rv=%d", r);
      return CUBEB_ERROR;
    }
  }"""
    new_output_failure = """#if TARGET_OS_IPHONE
  if (stm->output_unit != NULL && stm->output_unit != stm->input_unit) {
#else
  if (stm->output_unit != NULL) {
#endif
    r = AudioOutputUnitStart(stm->output_unit);
    if (r != noErr) {
      LOG("AudioOutputUnitStart (output) rv=%d", r);
#if TARGET_OS_IPHONE
      bool input_stopped_for_rollback = stm->input_unit == NULL;
      if (stm->input_unit != NULL) {
        OSStatus stop_input_result = AudioOutputUnitStop(stm->input_unit);
        input_stopped_for_rollback = stop_input_result == noErr;
        stm->ios_session_stop_failed = !input_stopped_for_rollback;
        if (!input_stopped_for_rollback) {
          LOG("AudioOutputUnitStop (input rollback) rv=%d; preserving initialized input unit and Session lease",
              stop_input_result);
        }
      }
      // Never uninitialize a voice-processing AudioUnit whose render path
      // could still be running after a failed stop. Leave its initialized
      // state intact so the normal stop/destroy path can retry safely.
      if (input_stopped_for_rollback && stm->voice_processing_initialized) {
        OSStatus uninitialize_result = AudioUnitUninitialize(stm->input_unit);
        if (uninitialize_result == noErr) {
          stm->voice_processing_initialized = false;
        } else {
          LOG("AudioUnitUninitialize/input rollback rv=%d", uninitialize_result);
        }
      }
      audiounit_restore_output(stm);
#endif
      return CUBEB_ERROR;
    }
  }"""
    suffix = replace_once(
        suffix, old_output_failure, new_output_failure,
        "output-start failure rollback"
    )

    # Rewrite only the original start-function tail. Never rewrite the rollback
    # lambda itself, which would otherwise recurse on its own error return.
    suffix = suffix.replace("return CUBEB_ERROR;", "return fail_after_acquire(CUBEB_ERROR);")
    suffix = suffix.replace("return r;", "return fail_after_acquire(r);")
    return prefix + new + suffix

cpp = replace_function(
    cpp, r'audiounit_stream_start_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start_internal", edit_start
)

# Internal starts can also be reached from context-wide recovery paths, not
# only the public outer-start entry point. Re-enter the recursive transaction
# guard so every AudioUnit start shares the same process-wide serialization.
cpp = replace_function(
    cpp, r'audiounit_stream_start_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start_internal transaction guard",
    lambda body: insert_function_entry(
        body,
        "#if TARGET_OS_IPHONE\n"
        "  cubeb_ios_audio_transaction_guard ios_transaction_guard;\n"
        "#endif\n",
        "serialize internal AudioUnit start",
    ),
)


def edit_stop(body):
    body = insert_function_entry(
        body,
        "#if TARGET_OS_IPHONE\n"
        "  cubeb_ios_audio_transaction_guard ios_transaction_guard;\n"
        "#endif\n",
        "serialize AudioUnit stop and lease release with process-wide transactions",
    )
    body = replace_once(
        body,
        "  OSStatus r;\n",
        "  OSStatus r;\n#if TARGET_OS_IPHONE\n"
        "  stm->ios_session_stop_failed = false;\n"
        "#endif\n",
        "reset stop-failure state immediately before attempting AudioUnit stops",
    )
    stop_calls = [
        ("r = AudioOutputUnitStop(stm->input_unit);\n    assert(ignore_errors || r == 0);",
         "r = AudioOutputUnitStop(stm->input_unit);\n"
         "#if TARGET_OS_IPHONE\n"
         "    if (r != noErr) {\n"
         "      stm->ios_session_stop_failed = true;\n"
         "      LOG(\"AudioOutputUnitStop (input) failed; retaining Session lease rv=%d\", r);\n"
         "    }\n"
         "#else\n"
         "    assert(r == 0);\n"
         "#endif"),
        ("r = AudioOutputUnitStop(stm->output_unit);\n    assert(ignore_errors || r == 0);",
         "r = AudioOutputUnitStop(stm->output_unit);\n"
         "#if TARGET_OS_IPHONE\n"
         "    if (r != noErr) {\n"
         "      stm->ios_session_stop_failed = true;\n"
         "      LOG(\"AudioOutputUnitStop (output) failed; retaining Session lease rv=%d\", r);\n"
         "    }\n"
         "#else\n"
         "    assert(r == 0);\n"
         "#endif"),
    ]
    for old_call, new_call in stop_calls:
        body = replace_once(body, old_call, new_call, "check AudioUnit stop result before releasing Session")
    body = replace_once(
        body,
        "  if (stm->output_unit != NULL) {",
        "  if (stm->output_unit != NULL\n"
        "#if TARGET_OS_IPHONE\n"
        "      && stm->output_unit != stm->input_unit\n"
        "#endif\n"
        "  ) {",
        "avoid stopping a shared input/output AudioUnit twice",
    )
    branches = [
        (
            "  if (stm->suspended) {\n    stm->suspended = false;\n    return;\n  }",
            "  if (stm->suspended) {\n    stm->suspended = false;\n    if (!stm->context->reconfiguring &&\n        !stm->ios_session_reconfiguring.load() &&\n        !stm->ios_session_stop_failed.load()) {\n      cubeb_ios_release_audio_session(stm);\n    }\n    return;\n  }",
            "suspended early return",
        ),
        (
            "    if (audiounit_unregister_output(stm)) {\n      return;\n    }",
            "    if (audiounit_unregister_output(stm)) {\n      if (!stm->context->reconfiguring &&\n        !stm->ios_session_reconfiguring.load() &&\n        !stm->ios_session_stop_failed.load()) {\n        cubeb_ios_release_audio_session(stm);\n      }\n      return;\n    }",
            "shared-output early return",
        ),
        (
            "  if (has_voice_input(stm) && !stm->voice_processing_initialized) {\n    return;\n  }",
            "  if (has_voice_input(stm) && !stm->voice_processing_initialized) {\n    if (!stm->context->reconfiguring &&\n        !stm->ios_session_reconfiguring.load() &&\n        !stm->ios_session_stop_failed.load()) {\n      cubeb_ios_release_audio_session(stm);\n    }\n    return;\n  }",
            "voice-processing early return",
        ),
    ]
    for old, new, label in branches:
        body = replace_once(body, old, new, label)
    trimmed = body.rstrip()
    if not trimmed.endswith("}"):
        raise SystemExit("audiounit_stream_stop_internal: function closing brace not found")
    # Insert the common release before the function's closing brace, not after it.
    return (trimmed[:-1] +
            "\n\n#if TARGET_OS_IPHONE\n"
            "  if (!stm->context->reconfiguring &&\n        !stm->ios_session_reconfiguring.load() &&\n        !stm->ios_session_stop_failed.load()) {\n"
            "    cubeb_ios_release_audio_session(stm);\n"
            "  }\n"
            "#endif\n}")

# The outer start boundary owns Context::mutex. Acquire the process-wide
# session here, compare the post-activation configuration with the snapshot
# captured when this stream's listener was registered, and rebuild before
# starting if activation changed the effective route/format. shutdown remains
# true during the rebuild so the locked helper does not stop an AudioUnit that
# has never started.
def edit_outer_start(body):
    body = replace_once(
        body,
        "  auto_lock context_lock(context->mutex);",
        "  auto_lock context_lock(context->mutex);\n#if TARGET_OS_IPHONE\n  cubeb_ios_audio_transaction_guard ios_transaction_guard;\n  if (stm->ios_session_stop_failed.load()) {\n    LOG(\"(%p) refusing restart until the previous AudioUnit stop succeeds\", stm);\n    return CUBEB_ERROR;\n  }\n#endif",
        "serialize the complete initial-start transaction after taking Context mutex",
    )
    old = """  stm->shutdown = false;
  stm->draining = false;

  int r = audiounit_stream_start_internal(stm);"""
    new = """  stm->draining = false;

#if TARGET_OS_IPHONE
  uint32_t preferred_output_channels =
      has_output(stm) ? stm->output_stream_params.channels : 0;
  if (!cubeb_ios_acquire_audio_session(stm, has_input(stm),
                                       has_voice_input(stm),
                                       preferred_output_channels)) {
    return CUBEB_ERROR;
  }

  // Activation can change category, sample rate, channel count or route.
  // Compare against the stream listener's setup-time snapshot and rebuild
  // under the already-held Context lock before starting the AudioUnits.
  uint64_t expected_route_generation = 0;
  if (cubeb_ios_update_audio_route(stm, &expected_route_generation)) {
    int reinit_result =
        audiounit_reinit_stream_locked(stm, DEV_INPUT | DEV_OUTPUT);
    if (reinit_result != CUBEB_OK) {
      cubeb_ios_release_audio_session(stm);
      return reinit_result;
    }
    // Do not start an AudioUnit whose route snapshot became stale while
    // another Context changed the process-wide AVAudioSession configuration.
    // The commit helper schedules a bounded retry on this Context's queue.
    if (!cubeb_ios_commit_audio_route(stm, expected_route_generation)) {
      cubeb_ios_release_audio_session(stm);
      return CUBEB_ERROR;
    }
  }
#endif

  stm->shutdown = false;
  int r = audiounit_stream_start_internal(stm);"""
    body = replace_once(body, old, new, "outer start acquire/compare/rebuild transaction")
    body = replace_once(
        body,
        """  if (r != CUBEB_OK) {
    return r;
  }""",
        """  if (r != CUBEB_OK) {
    stm->shutdown = true;
    return r;
  }""",
        "restore shutdown state after failed start",
    )
    return body

cpp = replace_function(
    cpp, r'audiounit_stream_start\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start", edit_outer_start
)


cpp = replace_function(
    cpp, r'audiounit_stream_stop_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop_internal", edit_stop
)
cpp = replace_function(
    cpp, r'audiounit_stream_stop\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop result propagation",
    lambda body: replace_once(
        body,
        "  audiounit_stream_stop_internal(stm);",
        "  audiounit_stream_stop_internal(stm);\n#if TARGET_OS_IPHONE\n"
        "  if (stm->ios_session_stop_failed.load()) {\n"
        "    LOG(\"(%p) stop failed; keeping the AudioUnit and Session lease available for retry\", stm);\n"
        "    return CUBEB_ERROR;\n"
        "  }\n#endif",
        "propagate AudioUnit stop failure before STOPPED callback",
    ),
)

# A stream whose AudioUnit cannot be rebuilt no longer owns the session.
# Other streams retain their ownership while the context is reconfigured.
cpp = replace_function(
    cpp, r'audiounit_reconfigure_context\s*\(cubeb \*\s*context\s*\)',
    "audiounit_reconfigure_context",
    lambda body: replace_once(
        body,
        "      stream->shutdown = true;\n      failed.push_back(stream);",
        "      stream->shutdown = true;\n#if TARGET_OS_IPHONE\n      cubeb_ios_release_audio_session(stream);\n#endif\n      failed.push_back(stream);",
        "release ownership for failed route rebuild",
    ),
)
cpp = replace_function(
    cpp, r'audiounit_reconfigure_context\s*\(cubeb \*\s*context\s*\)',
    "audiounit_reconfigure_context",
    lambda body: replace_once(
        body,
        "    if (audiounit_stream_start_internal(stream) != CUBEB_OK) {\n      stream->shutdown = true;\n      audiounit_stream_stop_internal(stream);\n      failed.push_back(stream);",
        "    if (audiounit_stream_start_internal(stream) != CUBEB_OK) {\n      stream->shutdown = true;\n      audiounit_stream_stop_internal(stream);\n#if TARGET_OS_IPHONE\n"
        "      if (!stream->ios_session_stop_failed.load()) {\n"
        "        cubeb_ios_release_audio_session(stream);\n"
        "      } else {\n"
        "        LOG(\"(%p) retaining Session lease after failed route-rebuild stop\", stream);\n"
        "      }\n"
        "#endif\n"
        "      failed.push_back(stream);",
        "release ownership after failed route restart",
    ),
)

# Close each distinct AudioUnit exactly once. Full-duplex configurations can
# share an AudioUnit pointer, so blindly disposing input and output separately
# risks a double uninitialize/dispose.
cpp = replace_function(
    cpp, r'audiounit_close_stream\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_close_stream distinct-unit cleanup",
    lambda body: replace_once(
        body,
        """  if (stm->input_unit) {
    AudioUnitUninitialize(stm->input_unit);
    AudioComponentInstanceDispose(stm->input_unit);
    stm->input_unit = nullptr;
#if TARGET_OS_IPHONE
    stm->voice_processing_initialized = false;
#endif
  }

  stm->input_linear_buffer.reset();

  if (stm->output_unit) {
    AudioUnitUninitialize(stm->output_unit);
    AudioComponentInstanceDispose(stm->output_unit);
    stm->output_unit = nullptr;
  }""",
        """  AudioUnit input_unit = stm->input_unit;
  AudioUnit output_unit = stm->output_unit;
  if (input_unit) {
    OSStatus uninitialize_result = AudioUnitUninitialize(input_unit);
    if (uninitialize_result != noErr) {
      LOG("AudioUnitUninitialize/input close rv=%d", uninitialize_result);
    }
    OSStatus dispose_result = AudioComponentInstanceDispose(input_unit);
    if (dispose_result != noErr) {
      LOG("AudioComponentInstanceDispose/input close rv=%d", dispose_result);
    }
  }

  stm->input_linear_buffer.reset();

  if (output_unit && output_unit != input_unit) {
    OSStatus uninitialize_result = AudioUnitUninitialize(output_unit);
    if (uninitialize_result != noErr) {
      LOG("AudioUnitUninitialize/output close rv=%d", uninitialize_result);
    }
    OSStatus dispose_result = AudioComponentInstanceDispose(output_unit);
    if (dispose_result != noErr) {
      LOG("AudioComponentInstanceDispose/output close rv=%d", dispose_result);
    }
  }
  stm->input_unit = nullptr;
#if TARGET_OS_IPHONE
  stm->voice_processing_initialized = false;
#endif
  stm->output_unit = nullptr;""",
        "dispose each distinct AudioUnit once and report cleanup errors",
    ),
)

# Destroy is an idempotent last-resort release for playback and capture alike.
cpp = replace_function(
    cpp, r'audiounit_stream_destroy_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_destroy_internal transaction guard",
    lambda body: replace_once(
        body,
        "  stm->context->mutex.assert_current_thread_owns();\n",
        "  stm->context->mutex.assert_current_thread_owns();\n"
        "#if TARGET_OS_IPHONE\n"
        "  cubeb_ios_audio_transaction_guard ios_transaction_guard;\n"
        "  if (stm->ios_session_stop_failed.load()) {\n"
        "    LOG(\"(%p) retrying failed AudioUnit stop before final close\", stm);\n"
        "    audiounit_stream_stop_internal(stm);\n"
        "    if (stm->ios_session_stop_failed.load()) {\n"
        "      LOG(\"(%p) AudioUnit stop still failed; disposing units before releasing Session lease\", stm);\n"
        "    }\n"
        "  }\n"
        "#endif\n",
        "retry a failed stop during final destruction before disposing AudioUnits",
    ),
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

# Split the reinitialization body from its lock-taking wrapper. The locked
# variant is the only safe entry point for a future start transaction that
# already owns Context::mutex; the public callback path keeps its old locking.
def split_reinit_lock(function):
    opening = function.find("{")
    if opening < 0:
        raise SystemExit("audiounit_reinit_stream: function body is missing")
    signature = function[:opening]
    lock = "  auto_lock context_lock(stm->context->mutex);"
    body = function[opening + 1:]
    if not body.startswith("\n" + lock + "\n"):
        raise SystemExit("audiounit_reinit_stream: expected Context lock at function entry")
    inner = body[len("\n" + lock + "\n"):]
    if not inner.rstrip().endswith("}"):
        raise SystemExit("audiounit_reinit_stream: incomplete function body")
    locked_signature = replace_once(
        signature, "audiounit_reinit_stream(", "audiounit_reinit_stream_locked(",
        "rename lock-aware reinit helper"
    )
    locked = locked_signature + "{" + "\n" + inner
    wrapper = (
        "\n\nstatic int\naudiounit_reinit_stream(cubeb_stream * stm, "
        "device_flags_value flags)\n{\n"
        "  auto_lock context_lock(stm->context->mutex);\n"
        "#if TARGET_OS_IPHONE\n"
        "  cubeb_ios_audio_transaction_guard ios_transaction_guard;\n"
        "#endif\n"
        "  return audiounit_reinit_stream_locked(stm, flags);\n"
        "}"
    )
    return locked + wrapper

cpp = replace_function(
    cpp, r'audiounit_reinit_stream\s*\(cubeb_stream \*\s*stm\s*,\s*device_flags_value\s+flags\s*\)',
    "audiounit_reinit_stream lock split", split_reinit_lock
)

# A single-stream route rebuild does not set Context::reconfiguring. Give
# that stream its own atomic guard so stop_internal preserves the pending
# process-wide AVAudioSession lease during stop/setup/restart.
cpp = replace_once(
    cpp,
    "  atomic<bool> destroy_pending{false};",
    """  atomic<bool> destroy_pending{false};
#if TARGET_OS_IPHONE
  atomic<bool> ios_session_reconfiguring{false};
  // Retain the process Session lease if an AudioUnit stop fails.
  atomic<bool> ios_session_stop_failed{false};
#endif""",
    "add per-stream iOS session-reconfiguration state",
)

# Connect process-wide AVAudioSession notifications to each stream's lifetime.
cpp = replace_once(
    cpp,
    """#if TARGET_OS_IPHONE
static void
audiounit_reconfigure_context(cubeb * context);
static void
audiounit_reconfigure_async(cubeb * context);
static void
audiounit_handle_route_change(void * user_ptr);
static void
audiounit_handle_media_services_reset(void * user_ptr);
static void
audiounit_handle_interruption(void * user_ptr, bool interrupted,
                              bool should_resume);
#else
static void
audiounit_reinit_stream_async(cubeb_stream * stm, device_flags_value flags);
#endif""",
    """#if TARGET_OS_IPHONE
static void
audiounit_reconfigure_context(cubeb * context);
static void
audiounit_reconfigure_async(cubeb * context);
static void
audiounit_handle_route_change(void * user_ptr);
static void
audiounit_handle_media_services_reset(void * user_ptr);
static void
audiounit_handle_interruption(void * user_ptr, bool interrupted,
                              bool should_resume);
#else
static void
audiounit_reinit_stream_async(cubeb_stream * stm, device_flags_value flags);
#endif

#if TARGET_OS_IPHONE
static int
audiounit_reinit_stream(cubeb_stream * stm, device_flags_value flags);
extern "C" bool cubeb_ios_add_audio_session_listener(
    void* aContext, dispatch_queue_t aQueue,
    void (*aInterruptionCallback)(void*, bool, bool),
    void (*aRouteCallback)(void*), void (*aResetCallback)(void*));
extern "C" void cubeb_ios_remove_audio_session_listener(void* aContext);
extern "C" bool cubeb_ios_update_audio_route(void* aContext, uint64_t* aGeneration);
extern "C" bool cubeb_ios_commit_audio_route(void* aContext, uint64_t aExpectedGeneration);
extern "C" bool cubeb_ios_begin_audio_session_reconfiguration(void* aStream);
extern "C" bool cubeb_ios_end_audio_session_reconfiguration(
    void* aStream, bool aRebuildSucceeded);
extern "C" bool cubeb_ios_resume_audio_session(void);
extern "C" void cubeb_ios_begin_audio_unit_transaction(void);
extern "C" void cubeb_ios_end_audio_unit_transaction(void);
class cubeb_ios_audio_transaction_guard {
 public:
  cubeb_ios_audio_transaction_guard() {
    cubeb_ios_begin_audio_unit_transaction();
  }
  ~cubeb_ios_audio_transaction_guard() {
    cubeb_ios_end_audio_unit_transaction();
  }
  cubeb_ios_audio_transaction_guard(
      const cubeb_ios_audio_transaction_guard&) = delete;
  cubeb_ios_audio_transaction_guard& operator=(
      const cubeb_ios_audio_transaction_guard&) = delete;
};
#endif""",
    "declare iOS per-stream audio session listeners",
)

cpp = replace_once(
    cpp,
    """};

bool
has_input(cubeb_stream * stm)""",
    """};

#if TARGET_OS_IPHONE
// These callbacks already run on the owning context's serial queue.
// Do not enqueue a second task: the destroy barrier must drain the actual
// rebuild operation before the stream object can be released.
static void cubeb_ios_reinit_stream_on_queue(void* aContext,
                                                uint64_t aExpectedGeneration) {
  cubeb_stream* stm = static_cast<cubeb_stream*>(aContext);
  if (!stm || stm->destroy_pending.load() ||
      std::atomic_exchange(&stm->reinit_pending, true)) {
    return;
  }

  bool notifyError = false;
  {
    // Keep the Context mutex and process-wide AudioUnit transaction only
    // around cubeb's internal state changes. Client callbacks are arbitrary
    // application code and must never run while either lock is held.
    auto_lock context_lock(stm->context->mutex);
    cubeb_ios_audio_transaction_guard ios_transaction_guard;
    // Destruction may begin while this callback waits for the Context mutex.
    // Recheck under the lifetime barrier before touching AudioUnit or leases.
    if (stm->destroy_pending.load()) {
      stm->reinit_pending = false;
      return;
    }
    // Stopped streams have no live AudioUnit render path to preserve. Leave
    // their route candidate uncommitted: the next start rechecks the current
    // process generation and rebuilds against the then-current route. This
    // avoids rebuilding every inactive stream on each device/session change.
    if (stm->shutdown.load()) {
      stm->reinit_pending = false;
      return;
    }
    stm->switching_device = true;
    stm->ios_session_reconfiguring = true;
    bool holdsSessionRequirements =
        cubeb_ios_begin_audio_session_reconfiguration(stm);
    int reinitResult = CUBEB_ERROR;
    if (!holdsSessionRequirements) {
      // Never rebuild a live AudioUnit without retaining its process-wide
      // AVAudioSession requirements. A missing/duplicate lease indicates a
      // lifecycle invariant failure; fail this stream rather than allowing
      // another Context's route transaction to change its session underneath.
      LOG("(%p) Route rebuild aborted: stream has no transferable audio-session lease.", stm);
    } else {
      reinitResult =
          audiounit_reinit_stream_locked(stm, DEV_INPUT | DEV_OUTPUT);
      bool sessionReconfigurationSucceeded =
          cubeb_ios_end_audio_session_reconfiguration(
              stm, reinitResult == CUBEB_OK);
      if (reinitResult == CUBEB_OK && !sessionReconfigurationSucceeded) {
        LOG("(%p) Could not restore the process-wide audio-session policy.", stm);
        reinitResult = CUBEB_ERROR;
      }
    }
    stm->ios_session_reconfiguring = false;
    if (reinitResult != CUBEB_OK) {
      // Clear all stream-owned transition state before notifying the client.
      // The client callback may synchronously stop or destroy this stream.
      stm->switching_device = false;
      stm->reinit_pending = false;
      notifyError = true;
    } else {
      // Do not consume a route change until its AudioUnit rebuild succeeds.
      if (aExpectedGeneration &&
          !cubeb_ios_commit_audio_route(stm, aExpectedGeneration)) {
        LOG("(%p) Route changed again while rebuilding the AudioUnit.", stm);
      }
      stm->switching_device = false;
      stm->reinit_pending = false;
    }
  }

  // The callback may synchronously destroy stm. Do not access it afterwards.
  if (notifyError) {
    LOG("(%p) Could not reopen the stream after an iOS audio-session change.", stm);
    stm->state_callback(stm, stm->user_ptr, CUBEB_STATE_ERROR);
  }
}

static void cubeb_ios_stream_interruption_callback(void* aContext,
                                                    bool aInterrupted,
                                                    bool aShouldResume) {
  if (aInterrupted || !aShouldResume) {
    return;
  }
  if (cubeb_ios_resume_audio_session()) {
    uint64_t expectedGeneration = 0;
    cubeb_ios_update_audio_route(aContext, &expectedGeneration);
    cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration);
  }
}

static void cubeb_ios_stream_route_callback(void* aContext) {
  // Ignore notifications that do not change this stream's effective route
  // or process-wide AVAudioSession configuration.
  uint64_t expectedGeneration = 0;
  if (cubeb_ios_update_audio_route(aContext, &expectedGeneration)) {
    cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration);
  }
}

static void cubeb_ios_stream_reset_callback(void* aContext) {
  if (cubeb_ios_resume_audio_session()) {
    uint64_t expectedGeneration = 0;
    cubeb_ios_update_audio_route(aContext, &expectedGeneration);
    cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration);
  }
}
#endif

bool
has_input(cubeb_stream * stm)""",
    "add per-stream iOS session callbacks",
)

cpp = replace_function(
    cpp, r'audiounit_stream_init\s*\(',
    "audiounit_stream_init",
    lambda body: replace_once(
        body,
        "  auto_lock context_lock(context->mutex);",
        "  auto_lock context_lock(context->mutex);\n"
        "#if TARGET_OS_IPHONE\n"
        "  cubeb_ios_audio_transaction_guard ios_transaction_guard;\n"
        "#endif",
        "serialize initial AudioUnit construction after acquiring Context mutex",
    ) if "cubeb_ios_audio_transaction_guard" not in body else body,
)
cpp = replace_function(
    cpp, r'audiounit_stream_init\s*\(',
    "audiounit_stream_init listener registration",
    lambda body: replace_once(
        body,
        "  *stream = stm.release();",
        """  *stream = stm.release();
#if TARGET_OS_IPHONE
  bool needsMediaServicesRecovery = cubeb_ios_add_audio_session_listener(
      *stream, context->serial_queue, cubeb_ios_stream_interruption_callback,
      cubeb_ios_stream_route_callback, cubeb_ios_stream_reset_callback);
  if (needsMediaServicesRecovery) {
    cubeb_stream* listenerStream = *stream;
    dispatch_async(context->serial_queue, ^{
      // Registration can happen after a media-services reset notification.
      // Recover the process-wide session without rebuilding this still-stopped
      // stream; its AudioUnit will be started against the restored route later.
      if (!listenerStream->destroy_pending.load()) {
        cubeb_ios_resume_audio_session();
      }
    });
  }
#endif""",
        "register stream audio-session listeners",
    ),
)

cpp = replace_function(
    cpp, r'audiounit_stream_destroy\s*\(',
    "audiounit_stream_destroy",
    lambda body: replace_once(
        replace_once(
            body,
            "  if (!stm->shutdown.load()) {",
            "  // Publish teardown before stopping so queued route/interruption\n"
            "  // callbacks cannot start another rebuild during destruction.\n"
            "  stm->destroy_pending = true;\n"
            "  if (!stm->shutdown.load()) {",
            "publish destroy_pending before stopping the AudioUnit",
        ),
        "  stm->destroy_pending = true;\n  // Execute close in serial queue to avoid collision",
        "#if TARGET_OS_IPHONE\n"
        "  // Stop accepting notifications, then let the serial-queue barrier\n"
        "  // drain callbacks that were already dispatched.\n"
        "  cubeb_ios_remove_audio_session_listener(stm);\n"
        "#endif\n"
        "  // Execute close in serial queue to avoid collision",
        "unregister audio-session listener before queue drain",
    ),
)


# Serialize route-dependent AudioUnit rebuild/start control paths across
# independent cubeb Context queues. The lock is acquired only after the
# owning Context mutex and is never used by real-time callbacks.
ios = replace_once(
    ios,
    "#include <map>",
    "#include <map>\n#include <mutex>",
    "include recursive AudioUnit transaction mutex",
)
ios = replace_once(
    ios,
    "static std::map<void*, cubeb_ios_audio_session_listener> sAudioSessionListeners;",
    "static std::map<void*, cubeb_ios_audio_session_listener> sAudioSessionListeners;\n"
    "static std::recursive_mutex sAudioUnitTransactionMutex;",
    "add process-wide AudioUnit transaction mutex",
)
ios = replace_once(
    ios,
    "}  // namespace\n\nextern \"C\" bool cubeb_ios_add_audio_session_listener(",
    "}  // namespace\n\n"
    "extern \"C\" void cubeb_ios_begin_audio_unit_transaction(void) {\n"
    "  sAudioUnitTransactionMutex.lock();\n"
    "}\n"
    "extern \"C\" void cubeb_ios_end_audio_unit_transaction(void) {\n"
    "  sAudioUnitTransactionMutex.unlock();\n"
    "}\n\n"
    "extern \"C\" bool cubeb_ios_add_audio_session_listener(",
    "export process-wide AudioUnit transaction lock with external C linkage",
)

# Track process-wide route/configuration epochs. Array equality alone cannot
# detect an A -> B -> A transition that occurs while another Context rebuilds
# its AudioUnit; the monotonically increasing generation closes that ABA gap.
ios = replace_once(
    ios,
    """  NSArray* output_devices;
};""",
    """  NSArray* output_devices;
  uint64_t configuration_generation;
  uint64_t pending_generation;
  uint64_t stale_commit_retry_generation;
  unsigned int stale_commit_retries;
  uint64_t stale_commit_recovery_generation;
};""",
    "add per-listener route generation",
)
ios = replace_once(
    ios,
    """static bool sAudioSessionInterrupted = false;
static bool sMediaServicesReset = false;""",
    """static bool sAudioSessionInterrupted = false;
static bool sMediaServicesReset = false;
static NSArray* sProcessAudioConfiguration = nil;
static uint64_t sAudioSessionConfigurationGeneration = 0;""",
    "add process-wide route generation state",
)
ios = replace_once(
    ios,
    """static NSArray* cubeb_ios_device_snapshot(
    NSArray<AVAudioSessionPortDescription*>* aPorts, NSString* aPreferredUID) {""",
    """static uint64_t cubeb_ios_observe_audio_configuration_locked(
    NSArray* aConfiguration) {
  if (!sProcessAudioConfiguration ||
      ![sProcessAudioConfiguration isEqualToArray:aConfiguration]) {
    [sProcessAudioConfiguration release];
    sProcessAudioConfiguration = [aConfiguration copy];
    ++sAudioSessionConfigurationGeneration;
  }
  return sAudioSessionConfigurationGeneration;
}

static NSArray* cubeb_ios_device_snapshot(
    NSArray<AVAudioSessionPortDescription*>* aPorts, NSString* aPreferredUID) {""",
    "add process-wide route generation observer",
)
# A notification is the earliest reliable point to record a route epoch,
# before callbacks are fanned out onto independent Context queues.
ios = replace_once(
    ios,
    """      auto routeChanged = ^(NSNotification* /* notification */) {
        @synchronized([AVAudioSession class]) {
          for (const auto& entry : sAudioSessionListeners) {""",
    """      auto routeChanged = ^(NSNotification* /* notification */) {
        @synchronized([AVAudioSession class]) {
          uint64_t routeGeneration =
              cubeb_ios_observe_audio_configuration_locked(
                  cubeb_ios_audio_configuration());
          for (const auto& entry : sAudioSessionListeners) {
            entry.second.stale_commit_retry_generation = routeGeneration;
            entry.second.stale_commit_retries = 0;
            entry.second.stale_commit_recovery_generation = 0;""",
    "record route generation before cross-context callback fanout",
)
ios = replace_once(
    ios,
    """    sAudioSessionListeners[aContext] = {
        aQueue,
        aInterruptionCallback,
        aRouteCallback,
        aResetCallback,
        [cubeb_ios_audio_configuration() copy],
        [cubeb_ios_input_device_snapshot() copy],
        [outputs copy],
    };""",
    """    // A Context identity has exactly one listener registration. Replacing
    // an existing entry would orphan its retained snapshots and silently
    // redirect callbacks to a different queue/function set.
    if (sAudioSessionListeners.find(aContext) != sAudioSessionListeners.end()) {
      NSLog(@"cubeb: duplicate audio-session listener registration for %p",
            aContext);
      return false;
    }
    NSArray* configuration = cubeb_ios_audio_configuration();
    uint64_t generation =
        cubeb_ios_observe_audio_configuration_locked(configuration);
    sAudioSessionListeners.emplace(aContext, cubeb_ios_audio_session_listener{
        aQueue,
        aInterruptionCallback,
        aRouteCallback,
        aResetCallback,
        [configuration copy],
        nil,
        [cubeb_ios_input_device_snapshot() copy],
        [outputs copy],
        generation,
        0,
        generation,
        0,
        0,
    });""",
    "initialize listener with current process route generation",
)

# Unregister the stream listener before the owning Context queue is drained.
# Do not synchronously wait on that queue while holding the AVAudioSession
# registry lock: route callbacks acquire Context state before consulting this
# registry, so a cross-queue wait here would invert the lock order.
_, add_listener_end = function_span(
    ios,
    r'extern "C" bool cubeb_ios_add_audio_session_listener\s*\(',
    "cubeb_ios_add_audio_session_listener removal insertion",
)
ios = (
    ios[:add_listener_end]
    + """

extern "C" void cubeb_ios_remove_audio_session_listener(void* aContext) {
  @synchronized([AVAudioSession class]) {
    auto listener = sAudioSessionListeners.find(aContext);
    if (listener == sAudioSessionListeners.end()) {
      return;
    }
    [listener->second.configuration release];
    [listener->second.pending_configuration release];
    [listener->second.input_devices release];
    [listener->second.output_devices release];
    sAudioSessionListeners.erase(listener);
  }
}
"""
    + ios[add_listener_end:]
)

ios = replace_function(
    ios,
    r'extern "C" bool cubeb_ios_update_audio_route\s*\(',
    "cubeb_ios_update_audio_route generation guard",
    r'''extern "C" bool cubeb_ios_update_audio_route(
    void* aContext, uint64_t* aGeneration) {
  if (aGeneration) {
    *aGeneration = 0;
  }
  @synchronized([AVAudioSession class]) {
    auto listener = sAudioSessionListeners.find(aContext);
    if (listener == sAudioSessionListeners.end()) {
      return false;
    }

    NSArray* configuration = cubeb_ios_audio_configuration();
    const uint64_t previousGeneration = sAudioSessionConfigurationGeneration;
    uint64_t generation =
        cubeb_ios_observe_audio_configuration_locked(configuration);
    const bool processConfigurationChanged =
        generation != previousGeneration;
    if ([listener->second.configuration isEqualToArray:configuration] &&
        listener->second.configuration_generation == generation) {
      return false;
    }

    // Keep the previous committed snapshot until this Context has rebuilt.
    // The generation distinguishes A -> B -> A transitions that plain array
    // equality would otherwise mistake for an unchanged route.
    [listener->second.pending_configuration release];
    listener->second.pending_configuration = [configuration copy];
    listener->second.pending_generation = generation;
    if (aGeneration) {
      *aGeneration = generation;
    }

    // A category/mode/channel policy change initiated by a stream start does
    // not necessarily arrive with a route-change notification. Fan the new
    // process epoch out to every other stream listener so AudioUnits in other
    // Contexts are rebuilt against the same process-wide AVAudioSession state.
    // The current stream is excluded because its caller owns this rebuild.
    if (processConfigurationChanged) {
      for (const auto& entry : sAudioSessionListeners) {
        if (entry.first == aContext) {
          continue;
        }
        entry.second.stale_commit_retry_generation = generation;
        entry.second.stale_commit_retries = 0;
        entry.second.stale_commit_recovery_generation = 0;
        dispatch_queue_t queue = entry.second.queue;
        void (*routeCallback)(void*) = entry.second.route_callback;
        void* listenerContext = entry.first;
        if (queue && routeCallback) {
          dispatch_async(queue, ^{
            routeCallback(listenerContext);
          });
        }
      }
    }
    return true;
  }
}''',
)
ios = replace_function(
    ios,
    r'extern "C" bool cubeb_ios_commit_audio_route\s*\(',
    "cubeb_ios_commit_audio_route generation guard",
    r'''extern "C" bool cubeb_ios_commit_audio_route(
    void* aContext, uint64_t aExpectedGeneration) {
  if (!aExpectedGeneration) {
    return false;
  }
  @synchronized([AVAudioSession class]) {
    auto listener = sAudioSessionListeners.find(aContext);
    if (listener == sAudioSessionListeners.end()) {
      return false;
    }
    NSArray* configuration = cubeb_ios_audio_configuration();
    uint64_t generation =
        cubeb_ios_observe_audio_configuration_locked(configuration);
    NSArray* candidate = listener->second.pending_configuration;
    const bool ownsCandidate =
        candidate && listener->second.pending_generation == aExpectedGeneration;

    // The generation is captured before AudioUnit rebuild and passed back by
    // that exact rebuild. Never acknowledge a newer candidate using hardware
    // objects that were configured for an older route epoch.
    // Retry budgets belong to the currently observed process generation.
    // A late completion from an older generation must not consume or reset
    // the budget for a newer route transaction.
    if (listener->second.stale_commit_retry_generation != generation) {
      listener->second.stale_commit_retry_generation = generation;
      listener->second.stale_commit_retries = 0;
    }
    bool committed = ownsCandidate &&
                     [candidate isEqualToArray:configuration] &&
                     aExpectedGeneration == generation;
    if (committed) {
      [listener->second.configuration release];
      listener->second.configuration = [candidate copy];
      listener->second.configuration_generation = generation;
      listener->second.stale_commit_retries = 0;
      listener->second.stale_commit_recovery_generation = 0;
    }
    // A stale completion may clear only the candidate it owns, and only
    // while another bounded retry will be dispatched. Once the retry budget
    // is exhausted, retain the exact pending generation as recovery evidence:
    // a later start or fresh route event can reconcile it instead of silently
    // forgetting that this listener never committed the current route.
    const bool scheduleRetry =
        !committed && listener->second.stale_commit_retries < 3;
    if (ownsCandidate && (committed || scheduleRetry)) {
      [listener->second.pending_configuration release];
      listener->second.pending_configuration = nil;
      listener->second.pending_generation = 0;
    }

    if (scheduleRetry) {
      // Bound immediate retries so continuous cross-Context session churn
      // cannot monopolize this serial queue. A fresh route notification
      // resets the budget; a later normal start also rechecks the epoch.
      ++listener->second.stale_commit_retries;
      dispatch_queue_t retryQueue = listener->second.queue;
      void (*retryCallback)(void*) = listener->second.route_callback;
      if (retryQueue && retryCallback) {
        dispatch_async(retryQueue, ^{
          retryCallback(aContext);
        });
      }
    } else if (!committed &&
               listener->second.stale_commit_recovery_generation != generation) {
      // Immediate retries are exhausted. Schedule exactly one delayed
      // recovery for this generation so a transient route/session race does
      // not leave an active stream stale until an unrelated future event.
      // The delayed block revalidates listener registration before invoking
      // the callback; it never dereferences aContext after listener removal.
      listener->second.stale_commit_recovery_generation = generation;
      dispatch_queue_t recoveryQueue = listener->second.queue;
      void (*recoveryCallback)(void*) = listener->second.route_callback;
      if (recoveryQueue && recoveryCallback) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC),
                       recoveryQueue, ^{
          bool listenerStillOwnsRecovery = false;
          @synchronized([AVAudioSession class]) {
            auto current = sAudioSessionListeners.find(aContext);
            listenerStillOwnsRecovery =
                current != sAudioSessionListeners.end() &&
                current->second.stale_commit_recovery_generation == generation &&
                current->second.pending_generation == generation;
          }
          if (listenerStillOwnsRecovery) {
            recoveryCallback(aContext);
          }
        });
      }
    }
    return committed;
  }
}''',
)

# Persist only after all transformations have passed their exact-match guards.
ios_path.write_text(ios)
cpp_path.write_text(cpp)
print("Applied guarded iOS audio-session lifecycle transformations.")
