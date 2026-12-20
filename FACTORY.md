# Factory design

## Seats

The judged room uses COAI Lead Production, COAI Engineer Production and COAI Reviewer Production. All three run Codex with gpt-6.1-sol at medium reasoning effort in separate Docker Sandboxes with skills disabled. Each seat has its own identity and conversation. The shared result checkout is mounted directly so committed artifacts are visible to all seats.

The lead owns the acceptance matrix, work allocation and release decision. The engineer owns implementation and reproducible build instructions. The reviewer independently tests the exact committed revision and reports evidence to the lead. The generic mandates in `mandates/` define these responsibilities.

## Operating procedure

Dispatch one stage specification at a time in a fresh room. The lead sends the complete task and requirements to each seat using structured BAND mentions. The engineer commits the stage and sends the full revision. The reviewer checks that revision independently. The lead records the gate decision and preserves accepted stages before the next specification is opened.

## Failure handling

A failed check returns its expected and observed behavior, reproduction and revision to the engineer. After two unsuccessful fixes the lead revisits the contract and decomposition. Unresolved issues remain visible in the gate decision.

## Rehearsal

The separate unscored toy rehearsal completed at revision c8a250a972b2ad647b5fe37771b5cbe5eb565cca. The reviewer reported 3,450 requests across six passes, including concurrent increments, restart and offline Docker checks at 2 CPUs and 3 GiB. The lead accepted the revision. Early handoffs lacked structured mention metadata; resending the full briefs with BAND identity mentions woke both seats. Work-board tools were unavailable, so the seats kept local work logs.

## Judged run measurements

Pending the actual judged run and `usage.json`. Record model usage, elapsed time, costs and any observed recovery from the authentic room and harness outputs after the run.