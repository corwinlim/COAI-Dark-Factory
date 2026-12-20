# COAI Dark Factory

COAI's Starfield x BAND Dark Factory entry targets the Exposure service. The factory uses three Codex seats in Band Desktop to plan, implement and independently verify staged work.

## Repository guide

- `FACTORY.md` describes the seat setup, workflow, measured evidence and failure handling.
- `mandates/` contains the generic instructions for the actual production seats.
- `room.json` will contain the full BAND session export for the judged run.
- `usage.json` will contain measured model usage from the event harness.
- Each completed `stage-N/` contains a self-contained service, Dockerfile and RUN.md.

## Reproduction

Build and start each completed stage using its RUN.md. From the official kickoff checkout, run `python -m harness check <result-repo> --track exposure` and `python -m harness run --track exposure --repo <result-repo> --stage N --out <checks-dir>` for each claimed stage.

## Status

Factory rehearsal passed. The judged Exposure run and submission evidence are in progress. Only completed stages and authentic BAND evidence will be published here.