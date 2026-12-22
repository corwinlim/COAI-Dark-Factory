# Build 16.3 — Safety boundary and reproducible runtime

Parent candidate: `183850e523dfddc9df21fdfd5cb14ca8e9509591`.
The original competition candidate remains frozen; this branch is post-submission
developer work, not an independent BAND review or a new competition score.

## Risk reduction

| Finding | Change | Evidence expected |
| --- | --- | --- |
| Contract test control routes disclose/replace state by design | Explicit service mode denies all test controls; one-time offline bootstrap; empty service mode fails closed | Synthetic HTTP and offline bootstrap tests, populated Docker service-mode probe |
| Unbounded body length and request threads | Body caps, single framing/auth/key header checks, bounded active threads and socket/body read deadline | Raw HTTP and overload regression tests |
| Container excess permissions | Read-only root, all capabilities dropped, no-new-privileges, PID cap, UID 10001 and private newly created data files | Docker inspect and Linux runtime checks; regression gate rejects relaxed settings |
| Mutable Python base tag | Pin the digest observed in verified Build 16.2 CI artifact 17510664005; record runtime versions and OS package inventory | Docker build and inventory receipt |
| Incomplete report counters could look green | Require explicit zero failure/skip/leak/fabrication counters | Negative gate tests |

The source base digest was read from the actual Build 16.2 `build.log` in
archive SHA-256 `8d3f94b8bd1e214cb1eb7b80d2c7aee63a3c724e2507bea126e64debdec948f7`,
not resolved from an arbitrary tag or guessed. Updating this digest deliberately
requires revalidation. The pinned official harness and SHA-pinned existing
GitHub actions remain unchanged.

## Gate

Local unit tests: `python -m unittest discover -s stage-1 -v` and
`python -m unittest discover -s tools -v`. CI runs these tests plus the complete
Build 16.2 full-volume/forced-restart/mixed-concurrency phases, then boots the
same synthetic populated volume in service mode and independently probes the
disabled test routes, authorization and preserved summary. CI checks actual
Docker settings and kernel-reported privileges; the official Stage 1 shipped
harness runs separately in its required harness mode. Only technical PASS is
possible automatically; release remains HOLD.

## Why continue / Stop criteria

Real runtime boundaries are more valuable than cosmetic features. Stop on a
security-control relaxation, unexpected test control response, state change,
latency breach, regression, official shown-suite failure, or inconsistent
provenance. No public deployment, main-branch merge or independent acceptance
claim without a separate sign-off.

## Limitations

Service mode is an internal restricted candidate, not a production-certified
HTTP service. Default harness mode is deliberately unsafe for untrusted
clients, by competition contract. The standard-library HTTP server has basic
security only; connection limits cannot prevent every slow-client or flood
attack. No TLS termination, distributed rate limiting, key vault, at-rest
encryption, CVE scanner, or production penetration test was added. Package
inventory provides visibility, not vulnerability assurance. Official Stage 1
only; Stage 2, private room evidence, and hidden suites are out of scope.
