# Exposure stage 1

Requires Docker Engine with Compose. From the repository root, build and start:

```sh
docker compose -f stage-1/compose.yaml up --build -d
curl --fail http://127.0.0.1:8080/health
```

For another port, use `PORT=8173 docker compose -f stage-1/compose.yaml up --build -d` and connect to port 8173. Compose creates the persistent named volume, publishes the selected port on loopback using Docker bridge networking, and limits the service to 2 CPU / 3 GiB. The image needs no runtime downloads or external services and works when the execution environment blocks outbound access. The offline Docker checks use `--network none`; inbound port publishing is checked separately using bridge networking. Initial state is empty; provision the contract's teams, deployments and tokens using `POST /_test/reset`.

The equivalent image build is `docker build -t exposure-stage1 stage-1`. To run without Compose:

```sh
docker run -d --name exposure-stage1 --cpus 2 --memory 3g \
  -e PORT=8080 -p 127.0.0.1:8080:8080 \
  -v exposure-stage1-data:/data exposure-stage1
```

The named volume is initialized automatically with the image's nonroot ownership. `docker restart exposure-stage1` keeps disk. With Compose, `docker compose -f stage-1/compose.yaml down` also keeps disk; do not add `--volumes` if state must survive.

## Checks

Python 3.14 is used in the image. No third-party Python packages are required. For the in-process regressions, use Python 3.10 or newer:

```sh
cd stage-1
python3 -m unittest -v
```

From the repository root, run the Docker HTTP, 50-way duplicate concurrency, actual SIGKILL/restart, token/refusal durability and transfer checks:

```sh
python3 stage-1/builder_check.py
```

Add `--load` for 20 teams, 300 deployments, 100 packages, 3000 releases, 600 advisories, 30 packages per deployment and 180 daily plans. This deliberately leaves plans unexecuted to retain 180000 simultaneous exposures. Every ordinary request must finish within 1 second; reset/import within 10 seconds. The harness uses its own uniquely named container, disables its network, uses port 8173, removes only that container, and retains the synthetic-data volume for inspection. It prints the volume name. These builder checks supplement independent reviewer verification.

For the final image and host port smoke (separate from the failed latency gate):

```sh
docker build -t exposure-stage1:final stage-1
python3 stage-1/final_smoke.py
```

## Design and transfer

The HTTP API is specified in SPEC.md. Errors have the specified code/message envelope. The planner implements the allowed ranked-exposure policy and chooses the oldest released newer version that closes the ranked exposure. A plan never changes running packages.

SQLite at `/data/exposure.sqlite3` is the durable source, using WAL and FULL synchronization. A process-wide lock serializes state reads, writes, resets and imports. The event transaction commits before sending any completed mutation or refusal response. Successful same-key replays return the stored response without another event. Caller identities survive token rotation, and all historic tokens stay reserved. The log records reset configuration, requests, completed responses, scans, changes, rotations and plans; exposure episodes and highest day reconstruct deterministically.

`GET /_test/export` returns the versioned event document. `POST /_test/import` validates the exact envelope, reset configuration, every logged operation, authorization role, validation rules, time/state transitions and original response by deterministic replay into isolated state before replacing the database in one transaction. Invalid imports leave current state intact. Keep export documents private because they necessarily contain configured tokens. No real tokens, exports or databases are bundled with the source. The unauthenticated test routes are required by the contract and must be isolated by the hosting environment when deployed.

The image runs one Python process as UID 10001. All API logic and persistence use the standard library. Request/credential bodies are never logged. To recover application code, retain the prior stage commit and rebuild its image; preserve the named data volume. The versioned event format is unchanged across this initial delivery.

## Post-submission hardening (Build 16.3)

**The image defaults to harness mode for compatibility with the contest.**
The Compose example is synthetic development only, with loopback publishing.
Never use it for real fleet data or credentials. Test reset, export and import
are unauthenticated by design in harness mode; exports contain configured
and historical tokens.

For a restricted internal service candidate, explicitly set
`EXPOSURE_MODE=service` and use a separately provisioned data directory/volume.
The service refuses to start with an empty event store or an invalid mode.
All `/_test/*` routes return 404 in service mode, even for the ops caller.
The normal bearer-authenticated API remains available. This is not a public
production deployment recipe.

Offline provisioning reads the same JSON schema as the contract's reset body
from a protected file, once, without starting an HTTP listener. The operator
must prepare a **new separate** volume and a read-only bootstrap file readable
by UID 10001, containing unique secrets; do not commit or log the file:

```sh
docker build -t exposure-stage1:restricted stage-1
docker volume create exposure-restricted-data
docker network create --internal exposure-restricted-net
# Set BOOTSTRAP_FILE to your absolute protected local JSON filepath.
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 128 \
  --mount type=volume,source=exposure-restricted-data,target=/data \
  --mount "type=bind,source=${BOOTSTRAP_FILE},target=/run/bootstrap.json,readonly" \
  -e EXPOSURE_MODE=service exposure-stage1:restricted \
  python /app/service.py --provision /run/bootstrap.json
docker run -d --name exposure-restricted --network exposure-restricted-net \
  --cpus 2 --memory 3g --memory-swap 3g --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 128 \
  --mount type=volume,source=exposure-restricted-data,target=/data \
  -e EXPOSURE_MODE=service exposure-stage1:restricted
```

Do not publish a port; clients require a separate authorized network path.
Repeated provisioning fails rather than replacing history. Do not provision
against a running instance. Newly created database files use owner-only
permissions; preexisting files/volumes are not automatically repaired.
SQLite events contain plaintext credentials and must be protected by encrypted
storage, access controls and an appropriate backup/retention policy.

HTTP bounds added post-submission: 64 active connection handlers (overload
closes new connections), 10s socket inactivity/absolute body-read deadline,
1 MiB ordinary POST / 32 MiB harness control POST, duplicate framing/auth/key
headers and transfer encodings rejected, at most 32 parsed query fields.
These are deployment limits outside the original bounded workload; validate
them against any new workload. They are not full denial-of-service protection.

Python's `http.server` is not recommended for production
([Python documentation](https://docs.python.org/3.14/library/http.server.html)).
Before public deployment, replace or front it with a reviewed production-grade
HTTP stack, TLS, request limits, monitoring, rate limits and secret management.
An immutable base-image digest is a reproducibility measure, not a vulnerability
scan. Build 16.3 records the OS package inventory and Python/SQLite versions;
CVE assessment and independent review are still required before release.
