#!/usr/bin/env python3
"""Static invariants for the iOS cubeb AVAudioSession lifecycle redesign.

Run only after Reynard's upstream iOS libcubeb patches have been applied to
engine/firefox. This is deliberately source-only; it never invokes a compiler.
"""
from pathlib import Path
import ast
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

# Validate the generator itself before trusting the generated source patches.
generator_path = Path(__file__).resolve().with_name("apply-audio-session-lifecycle.py")
generator_source = ""
if not generator_path.is_file():
    errors.append(f"Missing lifecycle generator beside validator: {generator_path}")
else:
    generator_source = generator_path.read_text()
    try:
        generator_ast = ast.parse(generator_source, filename=str(generator_path))
    except SyntaxError as error:
        errors.append(f"Lifecycle generator has Python syntax error: {error}")
    else:
        for node in ast.walk(generator_ast):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "replace_once"
                    and (len(node.args) != 4 or node.keywords)):
                errors.append(
                    "Lifecycle generator calls replace_once with an invalid "
                    f"argument shape at line {node.lineno}"
                )

def require(condition, message):
    if not condition:
        errors.append(message)

def function_body(source, signature, label):
    """Return a C/C++ function body with parameter-list and iOS-branch awareness."""
    matches = list(re.finditer(signature, source, re.MULTILINE))
    if not matches:
        errors.append(f"Missing function: {label}")
        return ""

    match = None
    opening = -1
    for candidate in matches:
        cursor = candidate.end()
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
        errors.append(f"Missing function definition body: {label}")
        return ""

    depth = 0
    quote = None
    escaped = False
    line_comment = False
    block_comment = False
    pp_active = True
    pp_stack = []

    def evaluate_ios_condition(kind, expression):
        expression = re.sub(r"/\*.*?\*/", "", expression)
        expression = expression.split("//", 1)[0].strip()
        if kind == "ifdef":
            if expression == "TARGET_OS_IPHONE":
                return True
            raise SystemExit(f"{label}: unsupported #ifdef condition: {expression!r}")
        if kind == "ifndef":
            if expression == "TARGET_OS_IPHONE":
                return False
            raise SystemExit(f"{label}: unsupported #ifndef condition: {expression!r}")
        normalized = re.sub(
            r"defined\s*\(\s*TARGET_OS_IPHONE\s*\)", "TARGET_OS_IPHONE", expression
        )
        if normalized in ("TARGET_OS_IPHONE", "1"):
            return True
        if normalized in ("!TARGET_OS_IPHONE", "0"):
            return False
        raise SystemExit(f"{label}: unsupported #if expression: {expression!r}")

    i = opening
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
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
                    condition = evaluate_ios_condition(kind, expression) if parent_active else False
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
                        if frame["parent_active"] and not frame["branch_taken"] else False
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
                else:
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
            delimiter_end = source.find("(", i + 2)
            if delimiter_end == -1 or delimiter_end - (i + 2) > 16:
                i += 1
                continue
            delimiter = source[i + 2:delimiter_end]
            terminator = ")" + delimiter + '"'
            literal_end = source.find(terminator, delimiter_end + 1)
            if literal_end == -1:
                raise SystemExit(f"{label}: unterminated raw string literal")
            i = literal_end + len(terminator)
            continue
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                if pp_stack:
                    errors.append(f"Unterminated preprocessor conditional: {label}")
                    return ""
                return source[opening + 1:i]
        i += 1

    errors.append(f"Unbalanced function body: {label}")
    return ""

deactivate_if_unowned = function_body(
    ios,
    r'static bool cubeb_ios_deactivate_audio_session_if_unowned_locked\s*\(',
    "cubeb_ios_deactivate_audio_session_if_unowned_locked",
)
release = function_body(
    ios,
    r'extern "C" void cubeb_ios_release_audio_session\s*\(',
    "cubeb_ios_release_audio_session",
)
acquire = function_body(
    ios,
    r'extern "C" bool cubeb_ios_acquire_audio_session\s*\(',
    "cubeb_ios_acquire_audio_session",
)
configure = function_body(
    ios,
    r'static bool cubeb_ios_configure_audio_session_locked\s*\(',
    "cubeb_ios_configure_audio_session_locked",
)
preferred_output_channels = function_body(
    ios,
    r'static bool cubeb_ios_configure_preferred_output_channels_locked\s*\(',
    "cubeb_ios_configure_preferred_output_channels_locked",
)
begin_reconfiguration = function_body(
    ios,
    r'extern "C" bool cubeb_ios_begin_audio_session_reconfiguration\s*\(',
    "cubeb_ios_begin_audio_session_reconfiguration",
)
end_reconfiguration = function_body(
    ios,
    r'extern "C" bool cubeb_ios_end_audio_session_reconfiguration\s*\(',
    "cubeb_ios_end_audio_session_reconfiguration",
)
add_listener = function_body(
    ios,
    r'extern "C" bool cubeb_ios_add_audio_session_listener\s*\(',
    "cubeb_ios_add_audio_session_listener",
)
remove_listener = function_body(
    ios,
    r'extern "C" void cubeb_ios_remove_audio_session_listener\s*\(',
    "cubeb_ios_remove_audio_session_listener",
)
resume = function_body(
    ios,
    r'extern "C" bool cubeb_ios_resume_audio_session\s*\(',
    "cubeb_ios_resume_audio_session",
)

route_configuration = function_body(
    ios,
    r'static NSArray\* cubeb_ios_audio_configuration\s*\(',
    "cubeb_ios_audio_configuration",
)

preferred_input = function_body(
    ios,
    r'extern "C" bool cubeb_ios_set_preferred_input\s*\(',
    "cubeb_ios_set_preferred_input",
)
update_route = function_body(
    ios,
    r'extern "C" bool cubeb_ios_update_audio_route\s*\(',
    "cubeb_ios_update_audio_route",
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
outer_start = function_body(
    cpp,
    r'audiounit_stream_start\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_start",
)
outer_stop = function_body(
    cpp,
    r'audiounit_stream_stop\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop",
)
stream_init = function_body(
    cpp,
    r'audiounit_stream_init\s*\(',
    "audiounit_stream_init",
)
stream_destroy = function_body(
    cpp,
    r'audiounit_stream_destroy\s*\(',
    "audiounit_stream_destroy",
)
ios_rebuild_callback = function_body(
    cpp,
    r'cubeb_ios_reinit_stream_on_queue\s*\(',
    "cubeb_ios_reinit_stream_on_queue",
)
stop = function_body(
    cpp,
    r'audiounit_stream_stop_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_stop_internal",
)
destroy = function_body(
    cpp,
    r'audiounit_stream_destroy_internal\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_stream_destroy_internal",
)
close_stream = function_body(
    cpp,
    r'audiounit_close_stream\s*\(cubeb_stream \*\s*stm\s*\)',
    "audiounit_close_stream",
)
require("AudioUnit output_unit = stm->output_unit" in close_stream and
        "output_unit != input_unit" in close_stream,
        "Stream close must dispose a shared input/output AudioUnit only once")
require("AudioUnitUninitialize/input close" in close_stream and
        "AudioUnitUninitialize/output close" in close_stream and
        "AudioComponentInstanceDispose/input close" in close_stream and
        "AudioComponentInstanceDispose/output close" in close_stream,
        "Stream close must report input/output uninitialize and dispose failures")
require(close_stream.find("AudioComponentInstanceDispose(input_unit)") <
        close_stream.find("stm->input_unit = nullptr") and
        close_stream.find("stm->output_unit = nullptr") > close_stream.find("AudioComponentInstanceDispose(output_unit)"),
        "AudioUnit handles must be cleared only after the distinct-unit cleanup attempts")
require("ios_session_stop_failed.load()" in destroy and
        "retrying failed AudioUnit stop before final close" in destroy and
        "audiounit_stream_stop_internal(stm)" in destroy,
        "Final destruction must retry an earlier failed AudioUnit stop")
require(destroy.find("audiounit_stream_stop_internal(stm)") <
        destroy.find("audiounit_close_stream(stm)") <
        destroy.find("cubeb_ios_release_audio_session(stm)"),
        "Destroy must retry stop, dispose AudioUnits, and only then release the process Session lease")
require("disposing units before releasing Session lease" in destroy,
        "Persistent stop failure during destruction must be logged before forced disposal")
reconfigure = function_body(
    cpp,
    r'audiounit_reconfigure_context\s*\(cubeb \*\s*context\s*\)',
    "audiounit_reconfigure_context",
)
require("audiounit_stream_stop_internal(stream)" in reconfigure and
        "if (!stream->ios_session_stop_failed.load())" in reconfigure and
        "retaining Session lease after failed route-rebuild stop" in reconfigure,
        "A failed route-rebuild stop must not release the stream's process Session lease")
enumerate_devices = function_body(
    cpp,
    r'audiounit_enumerate_devices\s*\(',
    "audiounit_enumerate_devices",
)

# Route generations must include process-wide session policy, not only hardware ports.
for field in ("session.category", "session.mode", "session.categoryOptions",
              "session.preferredInput.UID", "session.preferredOutputNumberOfChannels"):
    require(field in route_configuration,
            f"Audio route snapshot omits process-wide field: {field}")
for field in ("session.sampleRate", "session.IOBufferDuration",
              "session.inputNumberOfChannels", "session.outputNumberOfChannels",
              "session.currentRoute.inputs", "session.currentRoute.outputs"):
    require(field in route_configuration,
            f"Audio route snapshot omits hardware format/route field: {field}")

require("return sMediaServicesReset;" in add_listener and
        "sAudioSessionInterrupted ||" not in add_listener,
        "Listener registration must defer recovery during an active system interruption")

# Preferred-input changes share the same process-wide AVAudioSession lock.
require(preferred_input.lstrip().startswith("@synchronized([AVAudioSession class])"),
        "Preferred-input helper does not enter the shared session lock first")
require(preferred_input.count("@synchronized([AVAudioSession class])") == 1,
        "Preferred-input helper has an unexpected synchronization structure")
require("setPreferredInput:" in preferred_input,
        "Preferred-input setter disappeared from the iOS device-selection path")
require(re.search(r"if \(token == 0\) \{\s*return true;", preferred_input) is not None,
        "A null input token must preserve the system-selected route, not clear it")
require("!sActiveStreams.empty()" in preferred_input and
        "!sReconfiguringStreams.empty()" in preferred_input and
        "![currentUID isEqualToString:targetUID]" in preferred_input,
        "Preferred-input changes must be rejected while active or rebuilding streams own a different process-wide route")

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
require("cubeb_ios_configure_audio_session" not in setup,
        "audiounit_setup_stream mutates process-wide AVAudioSession state")
require("cubeb_ios_activate_audio_session" not in enumerate_devices,
        "Device enumeration still activates AVAudioSession")
require("setActive:YES" not in enumerate_devices,
        "Device enumeration directly activates AVAudioSession")

# AVAudioSession listener callbacks must be attached to each stream's
# lifetime, so system route/interruption/reset events reach AudioUnit rebuild.
# Listener identity is intentionally per stream, while callbacks are queued
# on the owning context's serial queue. Do not collapse this to one global
# route snapshot or reinterpret the callback context as a cubeb context.
require("cubeb_ios_add_audio_session_listener(\n       *stream, context->serial_queue" in generator_source,
        "Listener registration must use the stream identity and owning context queue")
require("cubeb_ios_remove_audio_session_listener(stm)" in generator_source,
        "Stream destruction must unregister the exact stream listener")
require("cubeb_stream* stm = static_cast<cubeb_stream*>(aContext);" in generator_source and
        "audiounit_reinit_stream(stm, DEV_INPUT | DEV_OUTPUT)" in generator_source,
        "System callbacks must rebuild the affected stream, not assume a context-wide rebuild")

require("cubeb_ios_add_audio_session_listener(" in stream_init,
        "Stream initialization does not register AVAudioSession listeners")
require(stream_init.find("audiounit_setup_stream") <
        stream_init.find("cubeb_ios_add_audio_session_listener("),
        "Per-stream route snapshot must be captured only after initial AudioUnit setup")
require("needsMediaServicesRecovery" in stream_init and
        "dispatch_async(context->serial_queue" in stream_init and
        "cubeb_ios_resume_audio_session()" in stream_init,
        "Stream initialization ignores a media-services reset that predates listener registration")
require("cubeb_ios_stream_route_callback" in stream_init and
        "cubeb_ios_stream_interruption_callback" in stream_init and
        "cubeb_ios_stream_reset_callback" in stream_init,
        "Stream initialization does not register all three system callbacks")
require("cubeb_ios_remove_audio_session_listener(stm)" in stream_destroy,
        "Stream destruction does not unregister AVAudioSession listeners")
require("sAudioSessionListeners.find(aContext)" in add_listener and
        "sAudioSessionListeners.end()" in add_listener and
        "sAudioSessionListeners.emplace(aContext" in add_listener and
        "sAudioSessionListeners[aContext]" not in add_listener,
        "Duplicate listener registration must be rejected rather than overwriting retained listener state")
require("sAudioSessionListeners.find(aContext)" in remove_listener and
        "sAudioSessionListeners.erase(listener)" in remove_listener,
        "Listener removal does not atomically unregister the stream from process-wide fanout")
require("listener->second.configuration release" in remove_listener and
        "listener->second.pending_configuration release" in remove_listener and
        "listener->second.input_devices release" in remove_listener and
        "listener->second.output_devices release" in remove_listener,
        "Listener removal does not release its retained Objective-C route snapshots")
require("dispatch_sync" not in remove_listener and
        "dispatch_barrier_sync" not in remove_listener,
        "Listener removal must not wait on a Context queue while holding the registry lock")
require(stream_destroy.find("stm->destroy_pending = true;") <
        stream_destroy.find("if (!stm->shutdown.load())") <
        stream_destroy.find("cubeb_ios_remove_audio_session_listener(stm)") <
        stream_destroy.find("dispatch_sync(stm->context->serial_queue"),
        "Stream teardown must publish destroy_pending before stop, unregister listeners, then drain its serial queue")
require("Publish teardown before stopping" in generator_source,
        "Destroy path does not document the early teardown publication")
require("destroy_pending.load()" in ios_rebuild_callback,
        "Inline iOS route rebuild does not reject a stream pending destruction")
require(ios_rebuild_callback.find("if (stm->shutdown.load())") <
        ios_rebuild_callback.find("audiounit_reinit_stream_locked"),
        "Stopped streams must defer route-dependent AudioUnit rebuild until their next start")
require("Leave their route candidate uncommitted" in generator_source,
        "Stopped-stream route deferral must preserve the pending generation for the next start")
require("std::atomic_exchange(&stm->reinit_pending, true)" in ios_rebuild_callback,
        "Inline iOS route rebuild does not deduplicate concurrent notifications")
require("audiounit_reinit_stream(stm, DEV_INPUT | DEV_OUTPUT)" in ios_rebuild_callback,
        "Inline iOS route rebuild does not rebuild AudioUnits directly")
require(ios_rebuild_callback.find("stm->reinit_pending = false;") <
        ios_rebuild_callback.find("stm->state_callback("),
        "Route rebuild error callback runs before clearing reentrancy state")
error_callback = ios_rebuild_callback.find("stm->state_callback(")
require(error_callback >= 0 and
        "return;" in ios_rebuild_callback[error_callback:],
        "Route rebuild error callback path does not return immediately")
require("stm->switching_device = false;" in
        ios_rebuild_callback[:error_callback] and
        "stm->reinit_pending = false;" in
        ios_rebuild_callback[:error_callback],
        "Route rebuild error callback may destroy a stream with transition flags still set")

lock_release_marker = "  }" + chr(10) + chr(10) + "  // The callback may synchronously destroy stm."
require("bool notifyError = false;" in ios_rebuild_callback and
        "if (notifyError)" in ios_rebuild_callback and
        lock_release_marker in ios_rebuild_callback and
        ios_rebuild_callback.find(lock_release_marker) <
        ios_rebuild_callback.find("stm->state_callback("),
        "Client error callback must execute after Context mutex and process transaction guard are released")
reinit_locked = function_body(
    cpp,
    r'audiounit_reinit_stream_locked\s*\(cubeb_stream \*\s*stm\s*,\s*device_flags_value\s+flags\s*\)',
    "audiounit_reinit_stream_locked",
)
reinit_wrapper = function_body(
    cpp,
    r'audiounit_reinit_stream\s*\(cubeb_stream \*\s*stm\s*,\s*device_flags_value\s+flags\s*\)',
    "audiounit_reinit_stream",
)
require("static int\naudiounit_reinit_stream(cubeb_stream * stm, device_flags_value flags);" in generator_source,
        "Per-stream callbacks lack a forward declaration for the lock-taking reinit wrapper")
require("auto_lock context_lock(stm->context->mutex)" not in reinit_locked,
        "Lock-aware reinit helper reacquires the Context mutex")
require("audiounit_reinit_stream_locked(stm, flags)" in reinit_wrapper and
        "auto_lock context_lock(stm->context->mutex)" in reinit_wrapper,
        "Reinit wrapper does not preserve the original Context-lock contract")
require("cubeb_ios_audio_transaction_guard ios_transaction_guard" in reinit_wrapper,
        "Context reinit wrapper is not serialized by the process-wide AudioUnit transaction")
require("auto_lock context_lock(stm->context->mutex)" in ios_rebuild_callback and
        "cubeb_ios_audio_transaction_guard ios_transaction_guard" in ios_rebuild_callback and
        "cubeb_ios_begin_audio_session_reconfiguration(stm)" in ios_rebuild_callback and
        "audiounit_reinit_stream_locked(stm, DEV_INPUT | DEV_OUTPUT)" in ios_rebuild_callback,
        "Route rebuild does not acquire Context then process-wide transaction lock before lease mutation and AudioUnit work")
require(ios_rebuild_callback.find("auto_lock context_lock") <
        ios_rebuild_callback.find("cubeb_ios_audio_transaction_guard") <
        ios_rebuild_callback.find("if (stm->destroy_pending.load())"),
        "Route rebuild does not recheck stream lifetime after waiting for the Context mutex")
require("stm->reinit_pending = false;" in
        ios_rebuild_callback[ios_rebuild_callback.find("if (stm->destroy_pending.load())"):],
        "A route callback abandoned after destroy begins leaves its reinit-pending flag stuck")
require(ios_rebuild_callback.find("auto_lock context_lock") <
        ios_rebuild_callback.find("cubeb_ios_audio_transaction_guard") <
        ios_rebuild_callback.find("cubeb_ios_begin_audio_session_reconfiguration"),
        "Route rebuild lock order must be Context mutex, coordinator, then lease registry")
require("auto_lock context_lock(stm->context->mutex)" in outer_start and
        "cubeb_ios_audio_transaction_guard ios_transaction_guard" in outer_start,
        "Initial start is not serialized under the same process-wide AudioUnit transaction")
require("cubeb_ios_audio_transaction_guard ios_transaction_guard" in start,
        "Internal AudioUnit start path can bypass process-wide transaction serialization")
require("auto_lock context_lock(context->mutex)" in stream_init and
        "cubeb_ios_audio_transaction_guard ios_transaction_guard" in stream_init and
        stream_init.find("auto_lock context_lock(context->mutex)") <
        stream_init.find("cubeb_ios_audio_transaction_guard ios_transaction_guard"),
        "Initial AudioUnit construction is not serialized after acquiring the Context mutex")
require("cubeb_ios_audio_transaction_guard ios_transaction_guard" in destroy,
        "Final stream destruction and lease release can bypass process-wide transaction serialization")
require(generator_source.count("std::recursive_mutex sAudioUnitTransactionMutex") == 1 and
        "sAudioUnitTransactionMutex.lock()" in generator_source and
        "sAudioUnitTransactionMutex.unlock()" in generator_source,
        "iOS helper patch does not provide one process-wide recursive transaction lock")
require('"#include <mutex>"' in generator_source,
        "iOS helper patch does not include the mutex implementation")

route_callback = function_body(
    cpp,
    r'cubeb_ios_stream_route_callback\s*\(',
    "cubeb_ios_stream_route_callback",
)
interruption_callback = function_body(
    cpp,
    r'cubeb_ios_stream_interruption_callback\s*\(',
    "cubeb_ios_stream_interruption_callback",
)
reset_callback = function_body(
    cpp,
    r'cubeb_ios_stream_reset_callback\s*\(',
    "cubeb_ios_stream_reset_callback",
)
require("pending_configuration" in ios and
        "[candidate isEqualToArray:configuration]" in ios,
        "Route acknowledgement must reject stale candidates changed by another Context")
require("sAudioSessionConfigurationGeneration" in ios and
        "pending_generation" in ios and
        "configuration_generation" in ios,
        "Per-stream route snapshots lack a process-wide monotonic configuration generation")
require("cubeb_ios_observe_audio_configuration_locked" in add_listener and
        "cubeb_ios_observe_audio_configuration_locked" in ios,
        "Listener registration and route callbacks do not share the process-wide route epoch")
require("aExpectedGeneration == generation" in ios,
        "Route commit is not tied to the exact generation captured before AudioUnit rebuild")
commit_body = function_body(
    ios,
    r'cubeb_ios_commit_audio_route\s*\(',
    "cubeb_ios_commit_audio_route",
)
require("if (!committed &&" in commit_body and
        "dispatch_async(retryQueue" in commit_body and
        "retryCallback(aContext)" in commit_body,
        "A stale route commit must schedule a nonblocking retry on its owning Context queue")
require("ownsCandidate" in commit_body and
        "listener->second.pending_generation == aExpectedGeneration" in commit_body and
        "aExpectedGeneration == generation" in commit_body,
        "Commit does not verify candidate ownership and exact current route generation")
require("if (ownsCandidate)" in commit_body,
        "A late stale rebuild can erase a newer pending route candidate")
require("uint64_t* aGeneration" in ios and
        "*aGeneration = generation" in ios,
        "Route snapshot update does not return the generation captured for rebuild")
require("previousGeneration = sAudioSessionConfigurationGeneration" in update_route and
        "processConfigurationChanged" in update_route,
        "A locally initiated process-wide AVAudioSession policy change is not distinguished from an unchanged generation")
require("for (const auto& entry : sAudioSessionListeners)" in update_route and
        "entry.first == aContext" in update_route and
        "dispatch_async(queue" in update_route and
        "routeCallback(listenerContext)" in update_route,
        "A process-wide category/mode/route change is not fanned out asynchronously to other stream listeners")
require("stale_commit_retry_generation = generation" in update_route and
        "stale_commit_retries = 0" in update_route and
        "stale_commit_recovery_generation = 0" in update_route,
        "Cross-Context fan-out does not reset stale-commit recovery state for the new generation")
require("uint64_t expectedGeneration = 0" in route_callback and
        "cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration)" in route_callback,
        "Route callback loses the exact generation between snapshot and AudioUnit rebuild")
require("listener->second.queue" in commit_body and
        "listener->second.route_callback" in commit_body,
        "Stale route retry must use the owning listener queue and callback")
require("stale_commit_retries < 3" in commit_body and
        "++listener->second.stale_commit_retries" in commit_body,
        "Stale route retry loop must have a finite per-listener retry budget")
require("listener->second.stale_commit_retries = 0" in commit_body,
        "A successful route commit must reset the stale retry budget")
require("entry.second.stale_commit_retries = 0" in ios,
        "A new route notification must reset the stale retry budget")


require("cubeb_ios_observe_audio_configuration_locked(" in ios and
        "auto routeChanged =" in ios and
        ios.find("cubeb_ios_observe_audio_configuration_locked(",
                 ios.find("auto routeChanged =")) <
        ios.find("for (const auto& entry : sAudioSessionListeners)",
                 ios.find("auto routeChanged =")),
        "Route notifications must advance the global epoch before Context callback fanout")
require("cubeb_ios_update_audio_route(aContext, &expectedGeneration)" in route_callback and
        "cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration)" in route_callback,
        "Route callback does not carry its captured generation into the matching rebuild")
require("cubeb_ios_update_audio_route(aContext, &expectedGeneration)" in interruption_callback and
        "cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration)" in interruption_callback,
        "Interruption recovery does not capture and commit its actual route generation")
require("cubeb_ios_update_audio_route(aContext, &expectedGeneration)" in reset_callback and
        "cubeb_ios_reinit_stream_on_queue(aContext, expectedGeneration)" in reset_callback,
        "Media-services reset recovery does not capture and commit its actual route generation")
require("cubeb_ios_commit_audio_route(stm, aExpectedGeneration)" in ios_rebuild_callback and
        ios_rebuild_callback.find("if (reinitResult != CUBEB_OK)") <
        ios_rebuild_callback.find("cubeb_ios_commit_audio_route(stm, aExpectedGeneration)"),
        "Route rebuild must commit only the exact generation it captured before rebuilding")
require("cubeb_ios_commit_audio_route(stm, expected_route_generation)" in outer_start and
        outer_start.find("audiounit_reinit_stream_locked") <
        outer_start.find("cubeb_ios_commit_audio_route(stm, expected_route_generation)"),
        "Initial-start route snapshot must commit only the generation used by its rebuild")
require("audiounit_reinit_stream_async" not in ios_rebuild_callback,
        "iOS route callback nests another async task behind the destroy barrier")
require("stm->reinit_pending = false" in ios_rebuild_callback,
        "Inline iOS route rebuild does not clear its pending state")
remove_at = stream_destroy.find("cubeb_ios_remove_audio_session_listener(stm)")
barrier_at = stream_destroy.find("dispatch_sync(stm->context->serial_queue")
require(remove_at >= 0 and barrier_at > remove_at,
        "Listener removal must precede the serial-queue destruction barrier")
require("audiounit_reinit_stream_async" in cpp and
        "DEV_INPUT | DEV_OUTPUT" in cpp,
        "Route/interruption/reset callbacks do not request a complete stream rebuild")

# A successful start must acquire using the actual stream identity.
require("sReconfiguringStreams" in ios,
        "No process-wide registry preserves stream requirements during route rebuilds")
require("sReconfiguringStreams" in configure,
        "Session policy aggregation omits streams temporarily rebuilding in another context")
require("sActiveStreams.empty() && sReconfiguringStreams.empty()" in resume and
        "cubeb_ios_configure_audio_session_locked(nullptr)" in resume,
        "Resume must preserve and reactivate the aggregate session while route-rebuild leases exist")
require("sActiveStreams.find(aStream)" in begin_reconfiguration and
        "sReconfiguringStreams.find(aStream)" in begin_reconfiguration and
        "duplicate audio-session reconfiguration begin" in begin_reconfiguration and
        "sReconfiguringStreams.emplace(aStream, active->second)" in begin_reconfiguration and
        "sReconfiguringStreams[aStream]" not in begin_reconfiguration and
        "sActiveStreams.erase(active)" in begin_reconfiguration,
        "Beginning a route rebuild must reject duplicate pending leases and insert before removing the active lease")
require("sReconfiguringStreams.erase(aStream)" in end_reconfiguration,
        "Ending a route rebuild does not release its pending requirements")
require("sActiveStreams.emplace(aStream, pending->second)" in end_reconfiguration and
        "refusing to restore a pending audio-session lease over an active lease" in end_reconfiguration and
        "sActiveStreams[aStream]" not in end_reconfiguration,
        "Ending a route rebuild must reject active/pending overlap instead of overwriting an existing active lease")
require("sActiveStreams.empty() && sReconfiguringStreams.empty()" in end_reconfiguration,
        "Route rebuild completion may deactivate while another context still owns or rebuilds a stream")
require("cubeb_ios_begin_audio_session_reconfiguration(stm)" in ios_rebuild_callback and
        "cubeb_ios_end_audio_session_reconfiguration(stm)" in ios_rebuild_callback,
        "Route rebuild does not hold and release process-wide session requirements")
require("if (!holdsSessionRequirements)" in ios_rebuild_callback and
        "Route rebuild aborted: stream has no transferable audio-session lease." in ios_rebuild_callback and
        ios_rebuild_callback.find("if (!holdsSessionRequirements)") <
        ios_rebuild_callback.find("audiounit_reinit_stream_locked(stm, DEV_INPUT | DEV_OUTPUT)"),
        "Route rebuild must abort before touching AudioUnit when the stream lease cannot be transferred")
require("sActiveStreams.empty() && sReconfiguringStreams.empty()" in release,
        "Session deactivation does not wait for all cross-context route rebuilds")
require("cubeb_ios_acquire_audio_session(stm" in start,
        "Stream start does not acquire ownership using its cubeb_stream identity")
require("cubeb_ios_acquire_audio_session(stm" in outer_start,
        "Outer start transaction does not activate/configure the session before checking the AudioUnit snapshot")
require("cubeb_ios_update_audio_route(stm, &expected_route_generation)" in outer_start,
        "Outer start transaction does not capture the post-activation route generation")
require("audiounit_reinit_stream_locked(stm, DEV_INPUT | DEV_OUTPUT)" in outer_start,
        "Outer start transaction does not rebuild the AudioUnit when activation changes its route/format")
require(outer_start.find("cubeb_ios_acquire_audio_session(stm") <
        outer_start.find("cubeb_ios_update_audio_route(stm, &expected_route_generation)") <
        outer_start.find("audiounit_reinit_stream_locked(stm") <
        outer_start.find("stm->shutdown = false"),
        "Outer start transaction order must be acquire, compare/rebuild, then start")
require("audiounit_reinit_stream_locked" not in start,
        "Inner AudioUnit start helper must not recursively invoke lock-aware reinit")
require("cubeb_ios_release_audio_session(stm" in start,
        "Failed-start paths do not visibly roll back stream ownership")

# The common stop path must release, including early-return branches.
require("cubeb_ios_release_audio_session(stm" in stop,
        "Common stop path does not release stream ownership")
require(re.search(
            r"#if TARGET_OS_IPHONE\s+cubeb_ios_release_audio_session\(stm\);\s*#endif\s*$",
            stop.rstrip(),
        ) is not None,
        "Common stop release is not inside audiounit_stream_stop_internal at function end")

rollback = re.search(
    r"auto fail_after_acquire = \[&\]\(int error\) \{\s*"
    r"cubeb_ios_release_audio_session\(stm\);\s*return error;\s*\};",
    start,
)
require(rollback is not None,
        "Failed-start rollback lambda is missing or recursively rewritten")
require("AudioOutputUnitStop (input rollback)" in start,
        "Output-start failure does not stop an input AudioUnit already started")
require("input_stopped_for_rollback = stop_input_result == noErr" in start and
        "if (input_stopped_for_rollback && stm->voice_processing_initialized)" in start,
        "A failed input stop must preserve the potentially running voice-processing AudioUnit")
require("preserving initialized input unit" in start,
        "A failed rollback stop must be explicitly reported without uninitializing the live unit")
require("AudioUnitUninitialize/input rollback" in start,
        "Failed voice-processing start does not unwind input-unit initialization")
require("ios_session_stop_failed = !input_stopped_for_rollback" in start and
        "retaining initialized input unit and Session lease" in start,
        "A failed input stop during start rollback must retain the process Session lease")
require("if (!stm->ios_session_stop_failed.load())" in start and
        "retaining AVAudioSession lease" in start,
        "Failed-start rollback must not release a Session lease while an AudioUnit may still run")
require("ios_session_stop_failed.load()" in outer_start and
        "refusing restart until the previous AudioUnit stop succeeds" in outer_start,
        "A stream with an unresolved stop failure must not be restarted over a possibly running AudioUnit")
require("ios_session_stop_failed.load()" in outer_stop and
        "return CUBEB_ERROR" in outer_stop,
        "Public stop must report AudioUnit stop failure before sending STOPPED")
require("ios_session_stop_failed = true" in stop and
        "AudioOutputUnitStop (input) failed" in stop and
        "AudioOutputUnitStop (output) failed" in stop,
        "Internal stop must capture both input and output AudioUnit stop failures")
require("stm->output_unit != stm->input_unit" in stop,
        "Internal stop must not stop a shared input/output AudioUnit twice")
require("!stm->ios_session_stop_failed.load()" in stop,
        "A failed AudioUnit stop must preserve its process-wide Session lease")
require(stop.count("!stm->ios_session_stop_failed.load()") >= 4,
        "Every early and common stop release path must preserve a failed-stop Session lease")
require(stop.find("stm->ios_session_stop_failed = false") > stop.find("OSStatus r;") and
        stop.find("stm->ios_session_stop_failed = false") < stop.find("AudioOutputUnitStop(stm->input_unit)"),
        "Stop-failure state must reset only when a new stop attempt is about to execute, not before early returns")
require("ios_session_stop_failed.load()" in outer_stop and
        outer_stop.find("audiounit_stream_stop_internal(stm)") < outer_stop.find("return CUBEB_ERROR") <
        outer_stop.find("CUBEB_STATE_STOPPED"),
        "Public stop must return an error before reporting STOPPED when either AudioUnit remains active")
require("audiounit_restore_output(stm)" in start,
        "Failed voice-processing start does not restore previously shared outputs")
require("setActive:NO" in deactivate_if_unowned and
        "sActiveStreams.empty()" in deactivate_if_unowned and
        "sReconfiguringStreams.empty()" in deactivate_if_unowned,
        "Shared deactivation helper must only deactivate after every stream lease is gone")
require("sAudioSessionDeactivationPending = !deactivated" in deactivate_if_unowned,
        "A failed final-owner deactivation is not retained as pending state")
require("sAudioSessionDeactivationPending" in release and
        "cubeb_ios_deactivate_audio_session_if_unowned_locked()" in release,
        "Release does not retry a previously failed unowned-session deactivation")
require("cubeb_ios_deactivate_audio_session_if_unowned_locked()" in end_reconfiguration,
        "Route-rebuild completion does not use the checked final-owner deactivation helper")
require("cubeb_ios_deactivate_audio_session_if_unowned_locked()" in resume,
        "Idle interruption recovery does not retry a pending final-owner deactivation")
require("sAudioSessionDeactivationPending = false" in acquire and
        "sAudioSessionDeactivationPending = false" in resume,
        "Successful session activation does not clear stale deactivation-pending state")
require("setActive:NO" in release or
        "cubeb_ios_deactivate_audio_session_if_unowned_locked()" in release,
        "Final-owner release does not deactivate AVAudioSession")
require("AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation" in deactivate_if_unowned,
        "Final-owner deactivation does not notify other audio apps")
require("sActiveStreams.empty()" in release and
        "sReconfiguringStreams.empty()" in release,
        "Release may deactivate AVAudioSession while a route-rebuild lease remains")
require("sReconfiguringStreams.erase(aStream)" in release,
        "Release does not clear a terminal stream's pending route-rebuild lease")
require("sActiveStreams.empty() && sReconfiguringStreams.empty()" in end_reconfiguration,
        "Route-rebuild completion may deactivate while another pending lease remains")
require("sActiveStreams.erase(aStream)" in release,
        "Release does not remove the exact active stream identity")
require("sReconfiguringStreams.erase(aStream)" in release,
        "Release does not remove a destroyed stream's pending rebuild lease")
require("removedActive && !removedReconfiguring" not in release,
        "Release must be idempotent across active and reconfiguring ownership")
require("!removedActive && !removedReconfiguring" in release,
        "Release does not safely ignore identities with no remaining lease")
require("sActiveStreams.emplace(aStream, candidate)" in acquire,
        "Acquire does not commit ownership after successful activation")
require(acquire.find("if (sAudioSessionInterrupted || sMediaServicesReset)") <
        acquire.find("cubeb_ios_configure_audio_session_locked(&candidate)"),
        "Acquire mutates the process-wide category before checking interruption/media-services reset")
require(acquire.find("sReconfiguringStreams.find(aStream)") <
        acquire.find("cubeb_ios_configure_audio_session_locked(&candidate)") and
        "setActive:YES error:&pendingActivationError" in acquire and
        "sActiveStreams.emplace(aStream, candidate)" in acquire,
        "A route-restarting stream must reactivate through its pending lease without creating a duplicate active lease")
require("cubeb_ios_configure_audio_session_locked(nullptr);" in acquire,
        "Acquire failure does not restore the policy for existing stream owners")
require("failed to restore audio-session policy after configuration rollback" in acquire,
        "Acquire does not report a failed rollback after candidate policy configuration fails")
require(acquire.find("setActive:YES") < acquire.find("sActiveStreams.emplace(aStream, candidate)"),
        "Acquire commits the stream lease before AVAudioSession activation succeeds")
require("activationError" in acquire and "error:&activationError" in acquire,
        "Acquire does not capture and report AVAudioSession activation errors")
require("setActive:YES" in acquire,
        "Acquire does not activate the session for a started stream")
require("setActive:YES" not in configure,
        "Configuration helper activates the session before stream start")
require("categoryError" in configure and "error:&categoryError" in configure,
        "Category configuration failure is not captured and reported")
require("setPreferredOutputNumberOfChannels:" not in configure,
        "Preferred output channels are mutated before AVAudioSession activation")
require("session.maximumOutputNumberOfChannels" in preferred_output_channels and
        "session.outputNumberOfChannels" in preferred_output_channels and
        "setPreferredOutputNumberOfChannels:" in preferred_output_channels and
        "error:&channelError" in preferred_output_channels,
        "Preferred output channel helper must clamp to the current route and report setter failures")
require("preferredOutputChannels" not in configure,
        "Category configuration still computes an unused/stale output-channel aggregate")
require(acquire.find("setActive:YES") < acquire.find("cubeb_ios_configure_preferred_output_channels_locked(&candidate)") <
        acquire.find("sActiveStreams.emplace(aStream, candidate)"),
        "Candidate output-channel preference must be applied after activation and before lease commit")
require("cubeb_ios_configure_preferred_output_channels_locked(nullptr)" in release and
        "cubeb_ios_configure_preferred_output_channels_locked(nullptr)" in resume and
        "cubeb_ios_configure_preferred_output_channels_locked(nullptr)" in end_reconfiguration,
        "Release, resume, and route completion must recompute aggregate output-channel policy")
existing_branch = acquire[
    acquire.find("auto existing = sActiveStreams.find(aStream)"):
    acquire.find("// Route reinitialization calls the ordinary internal start path")
]
require(re.search(r"if \(existing != sActiveStreams.end\(\)\) \{[\s\S]*?return true;", existing_branch) is not None and
        "cubeb_ios_configure_audio_session_locked" not in existing_branch and
        "cubeb_ios_configure_preferred_output_channels_locked" not in existing_branch,
        "A duplicate acquisition of an already-owned stream must be an idempotent no-op")
require("cubeb_ios_configure_preferred_output_channels_locked(nullptr)" in acquire,
        "A pending route-rebuild owner does not reapply its aggregate channel policy after activation")
candidate_activation = acquire.find("setActive:YES error:&activationError")
candidate_channels = acquire.find("cubeb_ios_configure_preferred_output_channels_locked(&candidate)")
candidate_commit = acquire.find("sActiveStreams.emplace(aStream, candidate)")
require(0 <= candidate_activation < candidate_channels < candidate_commit,
        "New-stream output-channel policy must run after successful activation and before ownership commit")
require("sActiveStreams.empty() && sReconfiguringStreams.empty()" in acquire and
        "cubeb_ios_deactivate_audio_session_if_unowned_locked()" in acquire,
        "A channel-policy failure after activation must deactivate an ownerless candidate session")
require("session.outputNumberOfChannels" in preferred_output_channels and
        re.search(r"preferredOutputChannels\s*\?", preferred_output_channels) is not None,
        "A zero channel requirement must fall back to the current route rather than issue an invalid zero-channel request")
require("cubeb_ios_release_audio_session(stm)" in destroy,
        "Destroy does not provide an idempotent last-resort release")
require(re.search(
            r"if \(audiounit_setup_stream\(stream\) != CUBEB_OK\) \{"
            r"[\s\S]*?cubeb_ios_release_audio_session\(stream\);",
            reconfigure,
        ) is not None,
        "Failed route rebuild leaves a stale AVAudioSession stream owner")
require(re.search(
            r"audiounit_stream_start_internal\(stream\) != CUBEB_OK"
            r"[\s\S]*?audiounit_stream_stop_internal\(stream\);"
            r"[\s\S]*?cubeb_ios_release_audio_session\(stream\);",
            reconfigure,
        ) is not None,
        "Failed route restart leaves a stale AVAudioSession stream owner")
require(stop.count("cubeb_ios_release_audio_session(stm)") == 4,
        "Stop does not release on all three early returns and the common path")
require("ios_session_reconfiguring" in cpp,
        "Single-stream route rebuild has no per-stream session-lease guard")
require("extern \"C\" bool cubeb_ios_begin_audio_session_reconfiguration(void* aStream)" in cpp and
        "void aStream, bool aRebuildSucceeded" in cpp,
        "C++ call site lacks matching declarations for session lease transition helpers")
require("stm->ios_session_reconfiguring = true" in ios_rebuild_callback and
        "stm->ios_session_reconfiguring = false" in ios_rebuild_callback,
        "Per-stream route rebuild does not bracket the stop/restart operation")
require(stop.count("ios_session_reconfiguring.load()") == 4,
        "All stop early-return and common paths must preserve the per-stream lease")
require(stop.count("!stm->context->reconfiguring") == 4,
        "Stop must preserve AVAudioSession ownership while route reconfiguration rebuilds AudioUnits")
require("if (!stm->context->reconfiguring &&" in stop,
        "Stop releases session ownership during a route-change rebuild")
require("cubeb_ios_audio_transaction_guard ios_transaction_guard" in stop,
        "AudioUnit stop and its session-lease release are not serialized with route/start transactions")

# A successful single-stream rebuild must transfer its preserved lease back
# to the active registry; a failed rebuild must discard that lease.
require("bool aRebuildSucceeded" in end_reconfiguration,
        "Reconfiguration completion does not distinguish success from failure")
require("if (aRebuildSucceeded)" in end_reconfiguration and
        "sActiveStreams.emplace(aStream, pending->second)" in end_reconfiguration and
        "refusing to restore a pending audio-session lease over an active lease" in end_reconfiguration and
        "sReconfiguringStreams.erase(pending)" in end_reconfiguration,
        "Successful rebuild must restore without overwriting an active lease and retire duplicate pending ownership")
require("sReconfiguringStreams.erase(pending)" in end_reconfiguration,
        "Reconfiguration completion does not retire the pending lease")
require("return cubeb_ios_configure_audio_session_locked(nullptr);" in end_reconfiguration or
        "if (cubeb_ios_configure_audio_session_locked(nullptr))" in end_reconfiguration,
        "Reconfiguration completion does not check the aggregate process audio-session policy")
require("sActiveStreams.erase(aStream);" in end_reconfiguration and
        "return false;" in end_reconfiguration,
        "Failed aggregate policy restoration can leave the rebuilt stream recorded as a healthy lease")
require(re.search(
            r"cubeb_ios_end_audio_session_reconfiguration\s*\(\s*"
            r"stm, reinitResult == CUBEB_OK\s*\)",
            ios_rebuild_callback,
        ) is not None and
        "sessionReconfigurationSucceeded" in ios_rebuild_callback and
        "reinitResult = CUBEB_ERROR" in ios_rebuild_callback,
        "Per-stream callback does not propagate process-wide session-policy restoration failures")

# Resume must not reactivate an idle session.
require("sActiveStreams.empty()" in resume,
        "Resume does not check whether logical owners remain")
require("setActive:YES" in resume,
        "Resume no longer restores an owned active session")

# Web playback must explicitly mix with other apps instead of taking
# exclusive audio focus. Preserve mixing when a recording stream is active.
require("AVAudioSessionCategoryOptionMixWithOthers" in ios,
        "Web audio category does not opt into MixWithOthers")
require(re.search(
            r"AVAudioSessionCategoryOptions options\s*=\s*"
            r"AVAudioSessionCategoryOptionMixWithOthers",
            ios,
        ) is not None,
        "Playback category does not default to MixWithOthers")
require(re.search(
            r"AVAudioSessionCategoryOptionAllowAirPlay\s*\|\s*"
            r"AVAudioSessionCategoryOptionMixWithOthers",
            ios,
        ) is not None,
        "PlayAndRecord category does not preserve MixWithOthers")

# A stale route snapshot must fail the outer start transaction, not merely
# reject the bookkeeping commit while allowing an AudioUnit configured for an
# obsolete hardware format to start.
require("return committed;" in commit_body,
        "Route commit does not report whether the hardware snapshot is still current")
require("return false;" in commit_body,
        "Route commit does not reject missing or stale pending snapshots")
require("const bool scheduleRetry =" in commit_body and
        "if (ownsCandidate && (committed || scheduleRetry))" in commit_body,
        "Retry exhaustion must preserve the uncommitted route candidate for later recovery")
require("stale_commit_retry_generation != generation" in commit_body and
        "stale_commit_retry_generation = generation" in commit_body,
        "Stale route retry budget is not isolated by process configuration generation")
require("entry.second.stale_commit_retry_generation = routeGeneration" in ios,
        "A route notification does not reset retry accounting for its exact generation")
require("listener->second.pending_generation = 0;" in commit_body,
        "Successful commits and scheduled retries must retire only their owned candidate")
require("stale_commit_recovery_generation" in commit_body and
        "dispatch_after(" in commit_body and
        "recoveryCallback(aContext)" in commit_body,
        "Retry exhaustion lacks a bounded delayed recovery attempt")
require("current != sAudioSessionListeners.end()" in commit_body and
        "current->second.pending_generation == generation" in commit_body,
        "Delayed recovery does not revalidate listener lifetime and pending generation")
require("entry.second.stale_commit_recovery_generation = 0;" in ios,
        "A new route generation does not invalidate an older delayed recovery")
require("listener->second.stale_commit_recovery_generation = 0;" in commit_body,
        "A successful route commit does not retire its delayed recovery token")
require("!cubeb_ios_commit_audio_route(stm)" in outer_start,
        "Outer stream start can proceed after a stale route commit")
require(re.search(
    r"if \(!cubeb_ios_commit_audio_route\(stm, expected_route_generation\)\) \{"
    r"[\s\S]*?cubeb_ios_release_audio_session\(stm\);"
    r"[\s\S]*?return CUBEB_ERROR;",
    outer_start,
) is not None,
        "Stale route commit does not roll back the start-time session lease")
require('extern "C" bool cubeb_ios_commit_audio_route(void* aContext, uint64_t aExpectedGeneration);' in
        generator_source,
        "C++ declaration does not expose the route commit result")
require('r\'extern "C" bool cubeb_ios_commit_audio_route' in generator_source,
        "Generator still emits a void route commit implementation")

if errors:
    print("Audio-session lifecycle validation FAILED:")
    for error in errors:
        print(f" - {error}")
    raise SystemExit(1)

print("Audio-session lifecycle static invariants passed (no compilation performed).")
