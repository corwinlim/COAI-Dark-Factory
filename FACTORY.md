# Factory design

## Seats

COAI Lead Final, COAI Engineer Final and COAI Reviewer Production are distinct Band Desktop seats. Each uses Codex, gpt-6.1-sol, medium effort, in its own Docker Sandbox with library skills disabled. The seats share the result checkout. The generic mandates in `mandates/` define their responsibilities.

The lead owns the acceptance matrix, work allocation and release decision. The engineer owns implementation and reproducible build instructions. The reviewer independently tests the exact committed revision and reports evidence to the lead.

## Operating procedure

Dispatch one stage at a time in a fresh room. The lead sends the complete task and requirements to each seat using structured BAND mentions. The engineer commits the stage and sends the full revision. The reviewer independently checks that revision. The lead records the gate decision and preserves accepted stages before the next specification is opened.

## Failure handling

A failed check returns expected and observed behavior, reproduction and revision to the engineer. After two unsuccessful fixes the lead revisits the contract and decomposition. Unresolved issues remain visible in the gate decision.

## Measurements

Record the actual room duration, model usage, estimated cost and observed recovery after the run. The event harness produces `usage.json` from recorded usage.