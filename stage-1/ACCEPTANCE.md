# Stage 1 acceptance and integration gate

Scope: `stage-1/` only. Requirements are supplied by the runtime task, restated in SPEC.md. No later stages or existing product source/docs/schemas. Lead owns specification/integration; engineer owns implementation/commits; reviewer owns independent verification.

## Packages

| ID | Owner | Deliverable / interface | Verification | Rollback |
|---|---|---|---|---|
| S1-CONTRACT | lead | SPEC.md, decisions, acceptance matrix | Review against supplied contract | Amend decision before implementation dependency |
| S1-BUILD | engineer | HTTP service, Dockerfile, RUN.md, complete committed stage | Reproducible commands and full commit revision | Retain prior commit; forward repair within stage-1 |
| S1-VERIFY | reviewer | Exact-revision independent evidence and failure ledger | Sequential checks below; repair rechecks | Preserve failed results and retest new revision |
| S1-GATE | lead | Final gate with commit, evidence, limits, handoffs | Both builder evidence and independent review required | BLOCKED if any required evidence absent |

## Acceptance matrix

| Contract | Observable acceptance | Failure / bound | Evidence needed |
|---|---|---|---|
| Delivery | Clean image builds; PORT binding; health ready; no runtime outbound dependency | 2 CPU, 3 GiB, <=60 s | Docker build/start commands, image/commit, health timing |
| Validation | Exact nested fields/types, integer booleans rejected, version grammar and numeric comparison, ranges, names | 422 atomically | Boundary requests and expected/observed responses |
| Authorization | Missing/old/unknown token401; unauthorized known caller403; team-hidden deployment404 | Precedence token > permission > path > body > retry > stale > state | Combined-failure cases |
| Time | Only successful 200/201 mutation advances highest day; reset0; stale rejected without domain change | day>=0 exact integers | Same-day, stale, failed future mutation and replay |
| Releases/advisories | Unique released pair and advisory id; any package advisory; single exploit marking | 409 named errors | Endpoint positive/negative cases |
| Scans | Only accepted scan replaces packages; empty clears; duplicates422; unknown release409 | Running state unaffected by plan/change/advisory | Before/after records and concurrent scans |
| Deployments | Existing ownership; sorted packages; last_scan_day nullable; changes affect future weights/plans | At least one criticality/windows field | Change day and scan interaction |
| Exposure lifecycle | Open/close/reopen correct; still-exposed version change preserves episode; fix_by immutable | Four severity bands; strict overdue boundary | Lifecycle sequence with summary checks |
| Reads | Team isolation, sorted tuple pagination, correct has_more/filter/cursor validation | limit1..500, default100 | Multi-page and hidden-id cases |
| Plans | Released newer targets, eligible windows, current package, unique pair, slots bound, maximality | One plan/day; zero slots; no running-state change | Independent invariant oracle and candidate calculation |
| Risk | Correct criticality, severity, exploit and overdue multiplication; summary current day | Exact integer arithmetic; likelihood not a weight multiplier | Independent totals before/after exploit/change |
| Retries | Same caller/key/path/body returns original status/body including refusal; rotated token keeps keys | Key1..200; reuse409; replay before stale; concurrency linearizes | Concurrent duplicate and distinct request runs |
| Persistence | Every acknowledged response survives abrupt kill/start, including failures and keys | Kept disk; no graceful shutdown reliance | Before/after comparison and actual forced restart |
| Transfer | Own export restores complete equivalent state/history/keys and token reservations | Bad imports422 atomically; <=10 s | Independent service import and continuation comparison |
| Load | Up to20 teams/300 deployments/100 packages/3000 releases/600 advisories/30 packages per deployment/180 days | <=50 in flight; <=1 s ordinary, <=10 s reset/import | Recorded dataset and per-request latency distribution/max |

## Decisions and risks

- D1: Interpret the malformed token-selector sentence as exactly one of `role` (value `feed` or `scanner`) and `team_id`, together with token/day. Team example remains exact. Role response identifies role/day without echoing token. This is a decision, not unambiguous source wording.
- D2: Compare parsed JSON bodies canonically for retry equivalence; preserve status/body of completed post-body-validation refusals. Earlier authorization/path/body checks retain their specified precedence. Reviewer must explicitly test refusal caching and rotations.
- D3: Preserve an exposure episode while the deployment remains exposed to that advisory, even if its current vulnerable version changes. Closure then renewed matching creates a new episode.
- Starting policy is allowed. Better loss optimization is optional; plan validity and maximality are required.
- Export document may contain configured test tokens by necessity; never commit actual runtime export/token material or print it in shared evidence. Use synthetic fixtures and redact evidence.
- Unknowns resolved by seats, never human hints during this judged run. After two evidenced failures of an issue, review its contract/decomposition before another fix.

## Evidence ledger and final gate

The independent reviewer records exact revision, commands, inputs, expected/observed results, timings and limitations in stage-1 evidence and BAND. Failure evidence must survive repairs. Builder supplies full commit before review; new repairs require a new full commit and recheck. Lead accepts only that verified revision; later evidence-only commits must identify both service revision and final artifact revision.

Gate starts **PENDING**, not PASS. Required evidence: build, health/resource limits, behavior, concurrency, abrupt restart, transfer, bounded-volume performance. Missing execution capability or unresolved defect yields **BLOCKED** with exact limitation.

Task gateway calls for TaskList and SharedTaskList were rejected in this runtime. Private tracking therefore remains a lossy in-memory checklist (no reliable task ids/history/dependencies); shared Work updates and room progress-report updates are unavailable. Room-plan publication is unavailable; these files are workspace planning artifacts, not a published room-plan snapshot.
