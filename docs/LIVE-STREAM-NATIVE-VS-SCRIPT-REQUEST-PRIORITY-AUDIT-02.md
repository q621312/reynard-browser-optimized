# Live Stream Network Priority: Native Media vs Script-Fetched Segments

Date: 2026-12-11

## Scope

Pinned Gecko source: `mozilla-firefox/firefox`
Pinned revision: `33d569888c777e03a147c8318550602589eca55d`
Reynard baseline: `0.24.3`

This audit distinguishes native HTML media network channels from JavaScript-managed live-stream pipelines. It is intended to prevent an ineffective global network-priority change.

## Confirmed native-media behavior

In `dom/media/mediaelement/HTMLMediaElement.cpp`, the native media channel setup:

1. Marks the channel load info as a media request with `SetIsMediaRequest(true)`.
2. Sets an initiator type of `audio` or `video`.
3. Queries `nsIClassOfService`.
4. Adds `nsIClassOfService::DontThrottle` unconditionally when the interface is available.
5. Adds `UrgentStart` only for the one-shot user-initiated start flag.

The source comment explicitly says media is unconditionally exempted from throttling so it can play fluently when the tab is switched to the background.

In `netwerk/protocol/http/nsHttpTransaction.cpp`, `EligibleForThrottling()` returns true only when `Throttleable` is set and `DontThrottle`, `Leader`, and `Unblocked` are absent. The native media channel's `DontThrottle` flag therefore excludes it from this transaction throttling path.

## Consequence

Do not add another blanket priority boost or another `DontThrottle` assignment for native HTML media. The existing implementation already provides that protection. Promoting every media request to `Leader` would be especially unsafe because Leader affects scheduling of other resources in the same request context.

This protection does not establish equivalent behavior for a custom JavaScript player. A player may fetch media segments through Fetch/XHR, WebSocket, WebTransport, or another script-managed path and feed decoded frames into WebCodecs, Canvas, or WebGL. Those requests are not automatically proven to be native `HTMLMediaElement` channels merely because they carry video.

## Safe implementation boundary

- Preserve the existing native media `DontThrottle` behavior.
- Do not globally change HTTP/2, HTTP/3, DNS, TCP keepalive, connection timeout, or socket scheduling.
- Do not promote all Fetch/XHR requests: ordinary application requests, ads, analytics, and background work could then compete with the live stream.
- Do not infer a protocol from a canvas element or from the wording of the player's warning.
- First identify the actual live page's transport and segment-request mechanism. Then any priority policy must be narrowly scoped to that player's media requests and must have a bounded lifetime tied to the active playback session.

## Next implementation gate

For a confirmed script-managed player, collect bounded, privacy-safe evidence sufficient to distinguish:
- request failures vs slow successful responses;
- segment transfer duration vs inter-segment gaps;
- transient failures vs sustained throughput collapse;
- actual path-switch events vs player quality/rendition changes.

Do not retain full URLs, query strings, cookies, authorization headers, or tokens. Prefer origin-level aggregation and reason counters. Avoid per-packet/per-frame logging and permanent high-frequency polling.

Only after the player transport is identified should a scoped request-priority or recovery change be implemented. If the player performs path selection internally, Gecko cannot impose the proposed switch debounce without an explicit player integration point.

## Validation status

- Pinned Gecko native media channel behavior inspected: yes.
- HTTP transaction throttling predicate inspected: yes.
- Native-media duplicate-priority change justified: no.
- Script-managed player transport identified: no.
- Runtime behavior changed: no.
- Build/device validation: not run.
- User-visible improvement claimed: no.
