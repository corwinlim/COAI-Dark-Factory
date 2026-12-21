# S1-BUILD evidence and failure ledger

This is builder evidence. Independent exact-revision review and the lead gate are separate requirements. All fixtures use synthetic tokens; no database or export is committed.

## Environment and scope

- Shared checkout: `/c/Users/Asus/COAI-Dark-Factory-Final`.
- Only `stage-1/` is delivered; lead-owned `SPEC.md` and `ACCEPTANCE.md` are preserved.
- Python 3.14.4; Docker Engine/client 29.9.1; Compose v5.6.0.
- TaskList, SharedTaskList and ProgressRead returned gateway EOF. Private tracking is a lossy local checklist. Shared task/progress updates are unavailable.
- Normal room messaging later returned `the disposition tool call belongs to a stale Codex turn`; gateway RoomSend returned `unknown tool "RoomSend"`. This prevents claiming a delivered review handoff until a room message is accepted.

## Reproducible checks

```sh
cd stage-1
python3 -m unittest -v
cd ..
python3 stage-1/builder_check.py --load
```

The seven regression tests cover nested/body validation and error precedence; numeric versions; exposure episodes and risk; sorting, team isolation and pagination; idempotency, canonical bodies, token rotations and cached refusals; SQLite reopen and atomic import; 50-way duplicates; an independent exposure/plan oracle; planner-cache overdue boundaries and invalidation.

The Docker harness builds the image, starts its own unique container with `--network none --cpus 2 --memory 3g -e PORT=8173`, checks health, exercises HTTP, kills with SIGKILL, restarts on the retained volume, and compares the entire exported state. It then tests full volume, export/import continuation, populated SIGKILL/restart, and 50 concurrent summary reads. It removes only its own container and retains its synthetic volume.

## Failed checks preserved

1. **Image source permissions.** Initial Docker image `sha256:9f264a0055edcf10761f5e076e5a08038e6e7508ce32320d7fee99d63b5af186`; container `exposure-builder-be7a809bf23d`; volume `exposure-builder-be7a809bf23d-data`. Expected healthy within 60s; observed process exit 2: `python: can't open file '/app/service.py': [Errno 13] Permission denied`. Cause: host source mode carried into root-owned COPY and was unreadable by UID 10001. Repair: `COPY --chmod=0444`. Subsequent health checks passed in 4.85s–5.73s.

2. **Full-volume import performance.** Image `sha256:2b93b6773182fa61f5c4969a3da431da1fdfa62ee740f0dcc8de8ce4b5cdda4b`; container `exposure-builder-3eed5102c14a`; retained volume `exposure-builder-3eed5102c14a-data`. Input: 20 teams, 300 deployments, 100 packages, 3000 releases, 600 advisories, 30 packages/deployment, 180 daily plans, 180000 current exposures. Import replay recomputed unchanged rankings for all daily plans. Expected import <=10s; observed HTTP client timeout at 60s during import. Repair: cache plan results only while all relevant domain state, weekday and overdue predicates are unchanged; memoize advisory/version matches. Recheck on next image passed import at 6.9101s.

3. **Ordinary full-volume request latency.** Image `sha256:0980c07846178a3e08944f53bee620dac3b6a535a4c708d2665d676161027d8a`; container `exposure-builder-bdb7f91140cb`; volume `exposure-builder-bdb7f91140cb-data`. Same full-volume input. All behavioral checks passed; 4086 HTTP calls measured median ordinary 0.0024s, max ordinary 1.0487s (limit 1s), max reset/import 6.9101s. The harness did not identify the slow endpoint in that run, so attribution was not proven. Inspection found export recursively copying all immutable historical response objects. Repair: snapshot the event-list index under the lock while retaining immutable historical objects; encode outside the lock. Harness now prints the five slowest endpoint timings, and repeats the complete workload.

4. **Initial regression assertion representation.** In-process export equality after reopen compared tuple response containers to JSON-decoded arrays. HTTP JSON was equivalent, but the test correctly exposed inconsistent internal export representation. Event responses now use arrays consistently. All seven regressions pass.

## Final builder run

**BLOCKED for request-latency acceptance.** The next image was `sha256:685561fab9797000c2dfba8fb7924eb14727ad63539c6025b3287acf5dc6c595`, container `exposure-builder-0f72f0b69f67`, retained volume `exposure-builder-0f72f0b69f67-data`. It became Docker-healthy in 59.050s. The baseline HTTP behavior, 50 duplicate requests and 50 distinct durable mutations all returned the expected results, but latency failed: 111 requests, ordinary max 20.6982s and median 13.8977s; reset/import max 0.1763s. The five slowest requests were `/releases` (20.0059s–20.6982s). This failed before reaching full volume or populated restart. The 50-duplicate batch took 30.8201s versus 0.1107s in the preceding run. The cause of the large timing variation is unproven. No further blind performance repair is made after this second latency failure; lead/reviewer involvement is required, and the room messaging rejection is recorded above.

The final source additionally makes health independent of the domain lock, removes an uncontracted 100MB request-body restriction, and uses numeric UID/GID 10001 directly instead of creating an account in the image. These changes do not resolve or claim to resolve the failed latency gate. All seven source regressions passed after those changes (1.165s). Compose configuration validation also passed. Final-source image build and port smoke evidence follow below when observed.

Raw logs are preserved in `stage-1/evidence/01-permissions-failure.txt` through `04-concurrent-latency.txt`. The standalone regression invocation is `(cd stage-1 && python3 -m unittest -v)`. The full Docker reproduction is `python3 stage-1/builder_check.py --load`.

Independent exact-revision clean Docker build, all behavioral checks, populated forced restart, full load and 50-way contention remain required. Prior small-state forced restart and import checks passed, and the 180000-exposure import passed in 6.9101s, but the complete gate has not passed.


## Final-source build and published-port smoke

`docker build -t exposure-stage1:final stage-1` succeeded. Final image: `sha256:90228e82954ec5a9d2b2b7e766437383b65d4ef8ca893029666ffabc49e3e50f`. Reproduction: `python3 stage-1/final_smoke.py` after that build. The final-source smoke passed: host-published health ready 7.9647s after docker run; UID 10001; CPU limit 2000000000 nanocpus; memory 3221225472 bytes; PORT=8173 published through a dynamically assigned loopback port. Health/reset/release/summary returned 200/204/201/200 in 0.0022s–0.0032s. Retained volume: `exposure-smoke-d15839965715-data`.

Two smoke/setup findings are preserved. On this daemon, a Docker internal network left the published port binding null (`05-internal-port-failure.txt`); RUN.md and Compose now use ordinary bridge networking for inbound publication. Offline behavior is independently tested under `--network none`; deployment-environment outbound filtering must permit inbound responses. This is an environment constraint, not an outbound API dependency. The first bridge smoke raced startup and received ConnectionResetError (`07-smoke-startup-race.txt`); the health wait now retries that transient alongside connection refusal. Its recheck passed (`08-final-port-smoke.txt`). Full final image build output is in `06-final-build.txt`.

This smoke PASS does not close the latency gate. Populated restart, 50-way contention and bounded-volume latency on the final exact commit require the independent reviewer. The previous full-volume import measurement and earlier small-state SIGKILL results are evidence for those precommit images only.

## Contract preservation hashes

- `SPEC.md`: `f169881383ca27242dee33c7223ba3aebc96e53a18a3008ac5c5904c66624c27`
- `ACCEPTANCE.md`: `9e36f27900b790f79acf5813ec663b5a06bfc62e2a8ed85b51567712e4cb4209`


## Correction after initial stage commit

Initial delivery commit: `17768a2e6cee4a4d11578ffb184b3e4b58664a99`. Pre-handoff review found JSON `null` accepted as a reset and import reset record because `State(reset=None)` conflated a supplied null with the unconfigured constructor default. A new regression reproduced 204 instead of the required 422; evidence is in `09-null-reset-regression.txt`. A distinct constructor sentinel repairs the root cause for reset and import. Null and other malformed root values must reject atomically. The following latest-candidate build and smoke supersede the earlier final-source build evidence for code revision selection; the unresolved performance limitation remains unchanged.


Latest corrected source: all seven regressions pass in 0.441s (`10-corrected-regressions.txt`). The corrected image cleanly built as `sha256:b0a2c662d46684805328843d6ea043f26e8daf1d6d5613eca9e99a1ce863befb` (`11-corrected-build.txt`). `python3 stage-1/final_smoke.py` passed on that image: host published-port health in 22.6176s, UID 10001, 2 CPU / 3 GiB, PORT=8173; reset/release returned 204/201; JSON null reset and null reset import history both returned 422; subsequent authenticated summary still returned 200 (`12-corrected-port-smoke.txt`). Ordinary smoke responses took 0.0020s–0.0654s. Retained volume: `exposure-smoke-d9cabb5e31f9-data`. These final-candidate results do not replace the outstanding full-volume/contention/populated-restart gate.
