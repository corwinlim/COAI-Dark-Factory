# Build 16.1 — Post-submission scan optimization (R1 follow-up)

The entrant reports submission is complete. This is a separate development branch,
based on the immutable competition candidate
`32e20d38b96d0378a2130d61313c2d3075d4d0e0`. It is not a replacement
competition submission, BAND-autonomous work, independent reviewer sign-off,
or an official score. The original verdict/evidence remains unchanged.

## Root cause and correction

The old service recomputed exposure matches for all packages present before or
after every successful scan, including unchanged packages. It invalidated the
entire summary, plan and sorted-exposure-key caches on every fresh scan. At
180,000 exposures, an interleaved summary could then traverse the whole fleet
while holding the state lock, delaying queued requests.

The new scan path compares the sorted package list, skips exposure refresh when
unchanged, and refreshes only advisories attached to added, removed or
version-changed packages otherwise. A changed scan invalidates the same caches as
before. Other domain mutations still invalidate conservatively. An unchanged
scan still updates last_scan_day, advances the global accepted day, is committed
to SQLite before acknowledgement, and honors the existing caller-scoped retry
contract. The summary cache validates its day, and plan cache keys account for
weekday and overdue-boundary changes. No API shape, database format, acceptance
threshold or container runtime dependency was changed.

## Reproduction

From the optimization branch:

```sh
cd stage-1
python -m unittest -v
python benchmark_mixed.py --strict-latency
```

To compare with the frozen baseline (from the repository root on Bash):

```sh
git show 32e20d38b96d0378a2130d61313c2d3075d4d0e0:stage-1/service.py > /tmp/coai-baseline-service.py
python stage-1/benchmark_mixed.py --service /tmp/coai-baseline-service.py
python stage-1/benchmark_mixed.py --strict-latency
```

The benchmark generates its own temporary synthetic SQLite state, starts the
selected service in a separate loopback-only process, and checks every response
body and status. Twenty-five unchanged scans use fresh keys alongside 25 summary
reads, launched by barrier. Three trials share one service process; the first
includes a cold summary, subsequent trials reuse state. Baseline mode reports
latency failures without failing the process unless --strict-latency is passed.

Fixture: 20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories,
30 running packages per deployment, 180,000 open exposures, day 179. This does
not exercise all 180 daily plans.

## Actual host results — 2026-12-22

| Measure | Baseline | Optimized |
|---|---:|---:|
| Original contract tests | 7/7 | 7/7 |
| New cache regressions | 1/3 | 3/3 |
| Correct mixed responses | 150/150 | 150/150 |
| Requests exceeding 1s | 26/150 | 0/150 |
| Worst latency across 3 trials | 1.447298 s | 0.173319 s |

A second optimized run with --strict-latency passed 150/150 responses, with
0 requests over 1s and worst latency 0.144209 s. Raw numeric output is preserved
in [build16-host-evidence.json](build16-host-evidence.json).
Untouched source and candidate source are identified by SHA-256 in that receipt.

## Acceptance boundaries

**Why continue:** the failure is reproducible on this host and the optimization
removes avoidable work while preserving observable behaviors. Regression coverage
includes reordered scans, time/overdue updates, durable retry/restart and partial
package changes.

**Stop / kill criteria:** don't release or merge into the submitted branch while
the official gate is unverified. The host results are not evidence of the original
2-vCPU/3-GiB, no-outbound Docker requirement. They do not cover independent
reviewer workload, actual forced container restart, all 180 days, or full official
harness. No production or public exposure of the test routes is authorized.

Next: on a supported Docker host, independently check the exact candidate using
the pinned official harness and original R1 reproduction in a separate client
cgroup. Repeat all acceptance checks (not just the optimized path) and preserve
both failed and passing raw evidence. Only a separate release decision can
promote the development branch. No changes to official submission materials.
