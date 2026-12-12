# Gecko Dependency Inventory — iOS arm64

## Scope and provenance

- Upstream repository: `mozilla-firefox/firefox`
- Required source revision: `33d569888c777e03a147c8318550602589eca55d`
- Release line: `FIREFOX_161_0_1_RELEASE`
- App source: Reynard 0.24.3
- Target: `aarch64-apple-ios`, Gecko application `mobile/ios`
- Deployment target: iOS 13.0 (the user's devices are iOS 15/16)
- This is a source/build-graph inventory, not a configured object-directory dependency graph. No modules are removed by this audit.

## Build profile recovered from the actual upstream build script

`tools/development/build-gecko.sh` creates a temporary `.mozconfig` with:

- `--enable-application=mobile/ios`
- `--target=aarch64-apple-ios`
- `--enable-ios-target=13.0`
- `--enable-optimize`, `--enable-release`, `--enable-rust-simd`, `--enable-lto`
- `--disable-debug`, `--disable-tests`, `--enable-bootstrap`

The script does not pass additional `--disable-*` feature switches. Therefore feature defaults and platform conditionals still determine much of the build. The script deletes its temporary `.mozconfig` after a successful build; the current source-only workflow does not produce a configured `config.status`, `mozinfo.json`, or link map. Do not infer the exact final library list from the script alone.

## Build graph and required subsystems

| Area | Source evidence at pinned revision | Classification |
|---|---|---|
| iOS application root | `mobile/ios/moz.build` adds `mobile/shared` and `mobile/ios/app` | Required |
| iOS shared app layer | `mobile/shared/moz.build` adds actors, chrome, components and modules | Required |
| DOM | `dom/moz.build` includes bindings, HTML, events, fetch, network, storage, workers, IPC, script, XHR, WebSocket and media | Required core; optional APIs need per-feature tracing |
| JavaScript | `js/src/moz.build` builds SpiderMonkey and exposes public JSAPI; JIT is a protected requirement | Required |
| Networking | `netwerk/moz.build` includes base, cookie, DNS, socket, MIME, stream conversion, cache, protocol, system, IPC and URL classifier | Required |
| Security | `security/moz.build` builds NSS/NSPR integration and TLS dependencies | Required |
| XPCOM | `xpcom/moz.build` includes strings, glue, base, data structures, I/O, components, threads, reflection and system | Required |
| Media | `dom/media/moz.build` includes platform decoders, MP4, WebCodecs, WebRTC, WebAudio, MSE and media element/session paths | Required for the requested browser/media behavior; individual codecs remain under review |
| Apple media | `dom/media/platforms/moz.build` gates Apple decoder/encoder sources on `MOZ_APPLEMEDIA` and links VideoToolbox, CoreMedia and AudioToolbox | Required; preserve hardware decode |
| Graphics | `gfx/moz.build` includes 2D, GL, layers, WebRender bindings, Skia and supporting text/image stacks | Required; inspect per-platform sources before trimming |
| iOS compositor | `gfx/layers/moz.build` includes NativeLayerCA, IOSurface and Metal shared-event paths for `uikit` | Required; preserve IOSurface/NativeLayerCA path |
| WebExtensions | `toolkit/components/extensions/moz.build` contains the built-in runtime, policy/security, schemas, storage and message IPC; Native Messaging entries are the scoped iOS exclusion | Keep minimal runtime for Reader View; Native Messaging remains excluded only on iOS |

## Candidates requiring deeper proof (not approved for removal)

1. **Toolkit diagnostics and desktop-facing components** — `toolkit/components/moz.build` has an unconditional directory list that includes items such as `aboutmemory`, `aboutprocesses`, `certviewer`, `printing`, `reader`, `remote` (conditional on `MOZ_HAS_REMOTE`), and other services. Directory presence is not proof of linked runtime cost: inspect each component's `moz.build`, manifest registration, generated registries, and references from the iOS app before proposing a change. The `reader` component is explicitly protected.
2. **Optional DOM APIs** — `dom/moz.build` lists WebGPU, MIDI, Gamepad, WebSerial, WebShare, WebTransport, VR, ONNX/ML, payments and other APIs. Each needs its configure flag, generated binding, component registration and runtime reference traced. Do not remove the whole DOM directory or bindings layer.
3. **Media formats/codecs** — `dom/media/moz.build` lists multiple format and codec directories. WebCodecs, MP4, platform decoders, WebRTC, WebAudio, MSE and stream handling are protected. Any codec candidate must be shown absent from the user's required sites and disabled through supported build flags, not removed by deleting source directories.
4. **Graphics backends** — `gfx/moz.build` lists multiple backends, while platform-specific files are selected in nested moz.build files. Retain uikit NativeLayerCA, IOSurface, WebRender, GPU video texture and IPC paths.
5. **Remote/debugging features** — the pinned `toolkit/moz.configure` sets `MOZ_HAS_REMOTE` only for gtk/windows/cocoa, so the uikit target does not build the toolkit remote component. However, `toolkit/toolkit.mozbuild` still includes `/devtools`; `MOZ_DEVTOOLS` defaults to `server`, and `devtools/moz.build` includes `server` on all targets (only the client is limited to `all`). The server tree contains socket, connector, actor and startup code. This is a concrete iOS package-trim candidate because the user does not need remote debugging, but exclude it only after a full pinned-source reference scan confirms no iOS app/runtime imports. Keep Gecko IPC/content/GPU process infrastructure; it is unrelated and required.

## Current disposition

- Confirmed iOS-only trim already present: Native Messaging module and its two XPIDLs are guarded out for `MOZ_WIDGET_TOOLKIT == "uikit"`; other platforms retain them.
- Confirmed platform guard: `MOZ_HAS_REMOTE` is false for `uikit`; the toolkit remote component is already excluded.
- Newly identified candidate: `devtools/server` is still included in the iOS source graph despite `MOZ_DEVTOOLS=server` default; pending full source-reference scan before any iOS-only exclusion.
- This is the first additional Gecko source trim; the generic DevTools server remains untouched pending separate dependency tracing.
- Next audit unit: resolve effective configure values for the exact iOS target, then trace toolkit component registrations and optional DOM API flags against the generated build graph.
- A source-only validation pass cannot establish binary size, memory, CPU, thermal or startup improvements. Those require a later full build and device measurements.
