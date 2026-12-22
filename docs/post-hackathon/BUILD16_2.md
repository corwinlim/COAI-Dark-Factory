# Build 16.2 — Isolated technical acceptance

**Post-submission engineering, not a replacement competition entry.** No
service implementation bytes changed in this build. The original main branch
and historical results remain frozen.

## Completed host proof

On a Linux host with Python 3.12.16, the new probe ran an actual service in a
separate process using a temporary SQLite database and synthetic tokens. The
server was killed and restarted four times. This is not Docker isolation.

| Phase | Requests | Max ordinary (s) | Max reset/import (s) | Result |
|---|---:|---:|---:|---|
| before | 111 | 0.047578 | 0.013517 | PASS |
| after | 10 | 0.007161 | 0.003596 | PASS |
| load | 4,086 | 0.371633 | 4.218669 | PASS |
| populated | 52 | 0.261976 | — | PASS |
| mixed | 151 | 0.249549 | — | PASS |
| mixed-restart | 78 | 0.368860 | — | PASS |

Total: 4,488 HTTP requests, no phase exit failures, no measured request beyond
its limit. The mixed phase includes 3 barrier-started batches of 50 requests
(25 unchanged scans and 25 summary reads) at day 179; 150/150 correct, zero
over 1s, worst individual mixed measurement 0.141594s. The other mixed-phase
request was the export. After forced restart, 75 same-key scan replays left
the export digest unchanged. See [raw numeric host evidence](build16-2-host-evidence.json).
The original 10 service tests and 9 gate-validator tests also passed.

The load fixture comes from the tracked historical builder probe and covers
20 teams, 300 deployments, 3,000 releases, 600 advisories, 180 daily plans
and 180,000 open exposures. This is a synthetic reproduction of the R1
failure shape, not the original judge's hidden fixture or independent review.

## Run the Docker technical gate

Requirements: Docker Engine (Linux containers), Git, Python 3.11+ with the
pinned official harness requirements installed. Use a clean, detached
developer checkout, separate from the competition workspace. The gate verifies
both full revisions, refuses dirty checkouts, and requires a fresh output
directory outside both repositories.

From WSL Bash or Linux, clone the development branch into a new directory.
Replace EXPECTED with the exact candidate commit you intend to test.

```bash
set -euo pipefail
EXPECTED='<full candidate SHA>'
HREV=eaa253c6a54a2c5bb65bc094519f5508f76f1979
STAMP=$(date +%Y%m%d_%H%M%S)
BASE="$HOME/coai-build16-2-$STAMP"
mkdir "$BASE"
git clone --branch post-hackathon/build16-scan-optimization \
  https://github.com/corwinlim/COAI-Dark-Factory.git "$BASE/candidate"
git -C "$BASE/candidate" checkout --detach "$EXPECTED"
git clone https://github.com/band-ai/starfield-buildathon-2026.git "$BASE/harness"
git -C "$BASE/harness" checkout --detach "$HREV"
python3 -m venv "$BASE/venv"
"$BASE/venv/bin/python" -m pip install -r "$BASE/harness/harness/requirements.txt"
docker version
"$BASE/venv/bin/python" "$BASE/candidate/tools/build16_gate.py" \
  --repo "$BASE/candidate" --harness "$BASE/harness" \
  --expected-revision "$EXPECTED" --out "$BASE/evidence"
```

The runner builds the exact candidate, starts a nonroot service (2 CPU, 3 GiB
RAM and no extra swap), verifies its source SHA-256 and resource configuration,
and creates a unique internal Docker network with no published ports. Each
probe phase uses a separately created client container rather than consuming
the service cgroup. A private per-run volume preserves service data across
SIGKILL restarts. Probe inputs are synthetic; only measurements/digests are
reported. Cleanup targets only these unique resources, never global Docker
pruning. On interruption, inspect the run prefix in gate.json before cleaning
up any specifically identified leftover resources.

The runner separately executes the pinned official isolated stage-1 shipped
suite and validates its report: full candidate revision, correct track/mode,
completed unfiltered run, all collected checks passed, no overshoot, correct
suite digest via the pinned harness validator. The offline submission-layout
check is informational because the private room and usage evidence are not
modified or republished here. Its exit code is separately recorded.

Required outputs: gate.json, per-command logs, the full mixed measurements,
and official/report.json if the official run starts. A PASS is possible only
if all scripted technical gates and cleanup pass; missing/incomplete evidence
or failed commands leave HOLD. A passing technical gate is **not** an official
competition score or an independent reviewer acceptance.

## Why continue / Stop criteria

Continue because the actual full-volume host reproduction passed, including
restart, transfer, and idempotency. Stop and preserve evidence if any body,
latency, revision, resource, report, or durability check fails. Even an isolated
technical PASS leaves release HOLD until an independent reviewer validates the
candidate and the team explicitly approves promotion. Never merge into the
frozen competition branch during judging. Do not publish real room exports,
tokens, or databases.
