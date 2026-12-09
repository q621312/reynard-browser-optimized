# Gecko Network Activity, DNS Worker and Connection Timer Audit 01

Date: 2026-12-09

## Immutable source

- Repository: `mozilla-firefox/firefox`
- Ref: `33d569888c777e03a147c8318550602589eca55d`
- Files inspected:
  - `netwerk/protocol/http/nsHttpConnectionMgr.cpp`
  - `netwerk/dns/nsHostResolver.cpp`
  - `netwerk/base/nsSocketTransport2.cpp`
  - `netwerk/protocol/http/nsHttpHandler.cpp`
  - `modules/libpref/init/StaticPrefList.yaml` (targeted pref review)

## 1. HTTP connection cleanup is already demand-driven

`nsHttpConnectionMgr::PruneDeadConnectionsAfter()` creates a one-shot timer for the next connection expiry. The manager tracks the next wake-up deadline and only reschedules when an earlier expiry is found.

`ConditionallyStopPruneDeadConnectionsTimer()` cancels and destroys that timer when there are no idle connections and no active HTTP/2 connections requiring management. Thus an idle browser with no relevant connections should not retain a permanent periodic prune timer.

Implication: do not globally lengthen/shorten connection TTL or replace the one-shot timer without real evidence. The timer already stops when no connection management work remains.

## 2. Active HTTP connections have a repeating timeout-management tick

`ActivateTimeoutTick()` arms a repeating-slack timer at 1000 ms while active connections require timeout management. It is cancelled when there are no active connections. This is distinct from the one-shot idle-connection pruning timer.

This is a possible source of periodic socket-thread work during long-lived active streams, but it is correctness-critical timeout handling. It must not be disabled for live streams. The next investigation should determine what work each tick performs and whether active idle/streaming connections actually require the same cadence.

## 3. DNS uses a persistent, dynamically sized thread pool

`nsHostResolver::Init()` configures a resolver thread pool:
- dynamic thread count up to `MaxResolverThreads()`;
- idle thread limit 8;
- idle-thread maximum timeout from `network.dns.resolver_thread_extra_idle_time_seconds`;
- negative timeout means idle threads never shut down;
- positive timeout is clamped between 0 and one hour;
- idle grace timeout is 100 ms.

The source comment explains that thread creation is expensive in part because native resolver initialization calls `res_init()`. Reusing a worker can therefore reduce repeated thread startup overhead, but retaining idle workers also consumes resources.

No iOS-specific runtime pref value was established in this pass. Do not set the timeout to zero or to infinity without measuring lookup frequency, worker wakeups, thread memory and battery impact on iOS 15/16.

## 4. DNS cache invalidation is correctness-sensitive

`FlushCache()` is invoked when network configuration changes because names resolved under the previous network may resolve differently. It removes or refreshes address records and can separately flush TRR records.

Do not suppress network-change invalidation to improve cache hit rate. That can preserve stale addresses across Wi-Fi/cellular/VPN/proxy transitions and cause connection failures.

## 5. TCP keepalive is not a global always-on behavior

The socket transport source states that the global keepalive preference affects a socket only if keepalive was specifically enabled for that socket. Per-socket values include idle time, retry interval and probe count. HTTP handler preferences separately configure short-lived and long-lived connection keepalive policy.

Disabling keepalive globally may save some network activity in certain cases but can break NAT mappings and long-lived connections; enabling it more aggressively can create periodic packets. No change is justified without knowing which sockets the live page and proxy path actually use.

## 6. Live stream and browser background activity must be separated

A live stream intentionally maintains active network I/O and may require timeout checks, TLS state, congestion control and keepalive behavior. The optimization target is not to suppress necessary stream traffic. It is to reduce unrelated background tab requests, speculative connections, redundant DNS lookups and timers after pages become inactive.

The connection manager already contains active-transaction classification and background throttling machinery. Further audit should trace:
- which class-of-service flags the active live page receives;
- whether background tabs continue speculative connections or revalidations;
- whether periodic requests come from page JavaScript, service workers, extensions, or browser internals;
- whether the socket thread is waking because of actual packet arrival or a timer;
- whether the browser uses a system proxy and how that changes DNS ownership.

## Optimization decision

No code patch is proposed.

Evidence-gated candidates:
1. Verify iOS 15/16 DNS worker idle timeout and resolver thread churn before tuning.
2. Trace the body of `TimeoutTick()` and identify per-tick work for active streaming sockets.
3. Measure speculative connection and preconnect activity for background tabs.
4. Aggregate DNS cache hit/miss, lookup duration, thread creation/shutdown and socket wakeup counts in a bounded test.
5. Check whether background tabs generate recurring network requests after being hidden.

Do not:
- disable HTTP timeout management;
- suppress DNS cache flush on network change;
- globally disable TCP keepalive;
- force-close all idle HTTP/2 connections;
- disable HTTP/2 or HTTP/3 as a generic battery optimization;
- shorten DNS worker idle timeout without measuring repeated resolver initialization;
- add per-packet or per-timer production logging.

## Validation status

- Exact pinned source inspected: yes.
- HTTP cleanup and timeout timer behavior documented: yes.
- DNS worker lifecycle documented: yes.
- TCP keepalive policy documented: yes.
- All iOS 15/16 network pref overrides verified: no.
- Active live-page network path identified: no.
- Patch implemented: no.
- Build/device validation: not applicable.
- Thermal/power improvement measured: no.
