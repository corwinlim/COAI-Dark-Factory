# Factory design and evidence ledger

**Status: PREPARATION / UNVERIFIED.** No BAND judged-room run, build, costs, or test pass has been observed in this repository. This document describes a proposed reusable factory, not accomplished results.

## Ownership and setup
Three distinct BAND Desktop seats:
- **architect**: specification decomposition, acceptance matrix, coordinator decision, final gate.
- **builder**: implementation, clean build, handoff with execution evidence.
- **verifier**: independent tests against requirements and adversarial defects.

The corresponding `mandates/*.md` files are generic. Their Harness and Model headers are PLACEHOLDERS; replace using the exact installed BAND seat identities. Seat names must match the exported room roster.

## Operating contract
Human provides an authorized runtime task specification to the fresh shared room. The architect packages complete requirements and acceptance criteria in direct messages. Builder implements, tests, and hands off change references plus reproducible outputs. Verifier independently reruns checks and either rejects defects with reproductions or supplies a grounded pass report. Architect checks acceptance coverage and records unresolved limitations.

No seat may ask the human for hints, approvals, debugging advice, or reruns after dispatch of a stage in the judged run. Generic standing instructions are not allowed to encode the task-specific business model.

## Defect detection and recovery
1. Compare delivered behavior with the *full specification*, including invariants and absent/invalid data paths, not just released samples.
2. Log a failure with requirement reference, observed-vs-expected result, command/reproduction and changed revision.
3. Builder fixes the root cause; verifier reruns the same reproduction and at least one surrounding regression.
4. After two failures on the same issue, architect rechecks the design assumption. Escalation is seat-to-seat; if unresolved, report BLOCKED instead of faking success.
5. Preserve accepted revisions so an earlier working deliverable is not overwritten by an unverified extension.

This is a **planned** recovery protocol. No actual recovered failure is being claimed. A real room transcript and matching revisions are required before describing a successful recovery to judges.

## Measured time and model expenditure
| Seat | Actual harness | Actual model | Input tokens | Output tokens | Cost | Duration |
| --- | --- | --- | --- | --- | --- | --- |
| architect | Not configured | Not configured | Unmeasured | Unmeasured | Unmeasured | Unmeasured |
| builder | Not configured | Not configured | Unmeasured | Unmeasured | Unmeasured | Unmeasured |
| verifier | Not configured | Not configured | Unmeasured | Unmeasured | Unmeasured | Unmeasured |

Populate from real run output only, including any manually measured nonstandard harness usage. Never invent a token count, timing, billing estimate, or acceptance result. Create `usage.json` using the event's actual harness usage command.

## Submitted-run provenance gate
- Fresh BAND room, fresh result repository, cleared agent memory.
- Actual seats exchange reciprocal `@handle` messages; there is real review/repair when such events occurred.
- Each completed stage's implementation is authored by the coding-agent seats, not added manually.
- Unmodified full-room `room.json` export; no fabricated/redacted replacement.
- No credentials appear in the full repository history or room export.
- Each stage includes source, Dockerfile and RUN.md; clean-build and isolated execution checks documented with observed outcomes.
- Real `README.md`, `FACTORY.md`, model usage, PDF and a <=5-minute YouTube recording showing BAND room and handoff.

## GO / NO-GO
**Current decision: NO-GO for submission as a completed project.** The preparation files are useful and intentionally separated from judged code. Stop criteria: missing actual seats/room, missing buildable first stage, incomplete real usage, missing video/PDF, any manual stage code, or any unverified PASS.

**Continue rationale:** establish reusable generic mandates and an auditable factory workflow so a real BAND run can satisfy the entry requirements without misleading provenance claims.
