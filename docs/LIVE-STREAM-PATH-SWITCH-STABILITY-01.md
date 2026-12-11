# Live Stream Path-Switch Stability — Implementation Gate

Date: 2026-12-11
Target: Reynard 0.24.3 overlay, iOS 15/16
Branch: fix/live-stream-path-switch-stability

## User-visible symptom

During live playback the page repeatedly reports network instability and automatically switches live paths. The exact site/player implementation is not yet identified.

## Root-cause boundary

A browser can influence transport behavior (DNS, sockets, connection reuse, scheduling), but the decision to switch a live-stream path is usually made by the site's player or its streaming SDK. Gecko's native HTMLMediaElement/MediaDecoder path does not necessarily own a JavaScript/WASM + WebGL player.

The current project evidence includes a WebGL2 Canvas player observation, but does not identify:
- the player SDK or its source;
- whether it uses HLS, FLV, DASH, WebRTC, WebSocket, or a proprietary protocol;
- whether path changes are triggered by player-side throughput, buffer, heartbeat, CDN errors, or explicit server redirects;
- whether the reported instability is a real transport failure or a player heuristic false positive.

Therefore a Gecko socket/DNS patch cannot honestly be claimed to fix the message. Broadly changing DNS cache invalidation, TCP keepalive, HTTP timeout ticks, or HTTP/2/3 would risk unrelated breakage and is explicitly rejected.

## Safe implementation policy for the player layer

When the player source or a supported hook becomes available, implement a path-switch governor with the following conservative starting values. These are tunable starting points, not universal network constants.

| Control | Initial policy | Purpose |
|---|---:|---|
| Failure debounce | 2 independent failures within 3 s | Ignore a single transient sample |
| Throughput degradation | below 1.2 × current rendition bitrate for 8 s | Avoid reacting to one low sample |
| Buffer danger | below 2 s and still declining | Treat actual playback risk as stronger evidence |
| Minimum path dwell | 30 s after a successful switch | Prevent oscillation |
| Post-switch cooldown | 15 s | Prevent immediate reverse switching |
| Recovery hysteresis | above 1.5 × rendition bitrate for 10 s | Require stronger evidence before upgrading/reverting |
| Hard-failure exception | confirmed disconnect, fatal decoder/segment error, or exhausted buffer | Allow immediate recovery when playback is genuinely at risk |

### Decision ordering

1. Preserve the current path while the buffer is healthy; do not switch based on a single RTT or throughput sample.
2. Distinguish a failed segment/request from a failed path. Retry the same path once with bounded backoff when the error is plausibly transient.
3. Switch only after independent evidence persists, unless a hard failure is confirmed.
4. After switching, pin the selected path for the dwell/cooldown window unless a hard failure occurs.
5. Avoid switching upward and downward on the same threshold; use separate degradation and recovery thresholds.
6. Preserve media timeline, playback position, audio continuity, and buffered segments where the player supports it.
7. Record aggregate reason codes and counters; never log stream URLs, tokens, cookies, or per-frame/per-packet data.

## Browser-side work that is safe now

- Keep Gecko's existing DNS invalidation on network changes.
- Keep active-connection timeout management enabled.
- Do not globally disable TCP keepalive or HTTP/2/HTTP/3.
- Do not force-close active streaming connections.
- Do not change global DNS resolver worker lifetime without iOS device measurements.
- Do not add periodic polling or per-packet logging.
- Preserve the existing audio session and background audio behavior during path changes.

These choices follow the source audit in `docs/NETWORK-DNS-CONNECTION-ACTIVITY-AUDIT-01.md` and the media/player ownership boundary in `docs/LIVE-VIDEO-BACKGROUND-SCHEDULING-AUDIT-01.md`.

## Required implementation once player ownership is identified

1. Capture a short, opt-in diagnostic snapshot of the active page: media element types, MediaSource/WebCodecs/WebRTC presence, worker ownership, request protocol and aggregate request outcomes.
2. Identify the actual player package and its path-switch decision function.
3. Implement the governor at that decision point, not by globally modifying Gecko networking.
4. Add deterministic tests for transient packet loss, delayed segment, slow CDN, true disconnect, buffer depletion, path oscillation, and recovery.
5. Run source overlay validation, then a full iOS build.
6. On iPhone 12 mini / iOS 16.2 and iPhone 7 / iOS 15, compare path-switch count, rebuffer duration, playback interruptions, CPU, memory, heat, and background music continuity.

## Status

- [x] Current repository branch and source baseline inspected.
- [x] Existing network/DNS and live-video ownership audits reviewed.
- [x] Safe player-side hysteresis/debounce policy specified.
- [ ] Player SDK / switching decision point identified.
- [ ] Runtime code changed.
- [ ] Deterministic tests added.
- [ ] iOS build and device validation completed.

No runtime behavior change or user-visible fix is claimed by this document. The next code patch must target the identified player decision point; otherwise it would be speculative and could make network recovery worse.
