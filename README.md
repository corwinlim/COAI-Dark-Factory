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

The judged Exposure run and submission evidence are in progress. Only completed stages and authentic BAND evidence will be published here.

## Post-submission engineering

The competition candidate is preserved at
[`32e20d38`](https://github.com/corwinlim/COAI-Dark-Factory/commit/32e20d38b96d0378a2130d61313c2d3075d4d0e0).
Development after the entrant-reported submission is separate from the judged
run. See [Build 16.1](docs/post-hackathon/BUILD16.md) for the reproducible scan
optimization, benchmark evidence, and outstanding acceptance gates.

- [Build 16.2](docs/post-hackathon/BUILD16_2.md): post-submission full-volume
  HTTP proof, isolated Docker runner, and pinned official-harness gate.
- [Build 16.3](docs/post-hackathon/BUILD16_3.md): explicit harness/service
  safety boundary, HTTP resource bounds, restricted container and pinned base
  image. Release remains on HOLD; these are post-submission changes only.
