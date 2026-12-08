# Favicon Store I/O Reduction

## Target
Pinned upstream baseline: Reynard 0.24.3, commit `7c091b9a7388bf3b7ae4a4809ce53cc02fb6d3d6`.

## Change
The favicon store previously invoked expiry pruning from its cache-hit path. The pruning routine enumerates image keys before and after deleting expired SQLite rows, then compares the sets and removes orphaned image files. That work is disproportionate when triggered by ordinary favicon reads.

This patch:
- throttles the full expiry sweep to at most once per 24 hours per app process;
- removes the SQLite timestamp-update transaction from the ordinary cached-favicon read path;
- leaves cache lookup, image loading, favicon fetching, persistence, and the 30-day expiry policy intact;
- does not change Gecko, JIT, webpage JavaScript, networking, media, or background audio.

## Trade-off
A favicon that is repeatedly read from cache will no longer extend its 30-day expiry merely because it was displayed. If it expires, it is fetched again through the existing path. This is an acceptable trade-off for reducing repeated synchronous database writes; the cache is non-essential and pages remain navigable.

## Validation status
Source-level patch only. It still requires:
1. clean `git apply --check` against the pinned upstream source;
2. iOS build;
3. device checks for favicon display, cache expiry, browsing, and energy/thermal behavior on iPhone 7 and iPhone 12 mini.

No measured battery or thermal improvement is claimed yet.
