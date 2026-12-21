EXPOSURE STAGE 1 — COMPLETE IMPLEMENTATION CONTRACT
Build only stage-1/ in shared result checkout C:\Users\Asus\COAI-Dark-Factory-Final (lead mount /c/Users/Asus/COAI-Dark-Factory-Final). No later stages. Use only this task's domain requirements; no source code, API documentation or schemas from existing products. Only HTTP API required. Service tracks deployment software, published advisories and daily upgrade plans, without running the fleet. Releases/advisories come from feed, scans from scanner, plans from ops. Do not use test-specific code. Keep secrets out of artifacts.

GLOBAL INVARIANTS, including concurrency/retries:
(1) Only latest accepted scan changes what a deployment runs.
(2) Exposed exactly when running advisory package at a version in any advisory range.
(3) Plan only for deployments whose windows include day, only packages they run, only released versions newer than current; at most slots and one upgrade per deployment/package.
(4) Fewer than slots upgrades only if no further upgrade allowed by (3) closes an open exposure.
(5) Fix-by set at exposure opening and never changes.
Days integer >=0; exact arithmetic; all teams/deployments preexist references. No vulnerability scanning, exploit detection, installation or notifications.

DELIVERY: Runnable HTTP service, Dockerfile, RUN.md with build/start command requiring no manual setup. Language/framework/storage unrestricted. Image starts with PORT environment and port mapping. Build has network; runtime has no outbound access. Limits: 2 vCPU, 3 GiB, healthy <=60s, <=50 in-flight requests; <=20 teams, 300 deployments, 100 packages, 3000 releases, 600 advisories, 30 packages/deployment, 180 days. Each request <=1s; reset/import <=10s. Disk kept across container restart. Every sent response remains true after abrupt restart, including completed idempotent refusals.

DAY/VERSION/NAMES: State mutations carry day. day lower than highest accepted ->409 stale_time with no domain mutation. Highest accepted rises ONLY on 200/201; reset separately sets 0. Day d in windows iff d mod 7 member. Version exactly MAJOR.MINOR.PATCH, each component 0 or 1..9 digits without leading zero; numeric tuple comparison, nothing else accepted; invalid ->422 validation_failed. Range exactly {introduced:version|null,fixed:version|null}; lower inclusive, upper exclusive; if both set introduced<fixed. Package regex ^[a-z0-9][a-z0-9-]{0,63}$; team/deployment/advisory ids ^[A-Za-z0-9_.:-]{1,64}$. Ordering string character-by-character.

RUNTIME/ERROR ORDER:
GET /health ->200 once ready.
Error JSON {"error":{"code":"<code>","message":"<text>"}}.
Malformed JSON/body, missing field, wrong type, out-of-range, unknown field in any body/nested object ->422 validation_failed. Unknown path id ->404 not_found.
Order: token, caller permission, path ids, body, repeated key, stale_time, required state. First failure wins.
POST /_test/reset unauthenticated replaces all state ->204:
{"teams":[{"team_id":"t1","token":"..."}],"deployments":[{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3]}],"feed_token":"...","scanner_token":"...","ops_token":"..."}
Invalid ->422 atomic no change. Ids/tokens unique nonempty; ids follow above grammar. criticality integer 1..5, windows nonempty distinct ints 0..6; deployment team listed. Reset highest day=0, no releases/advisories/scans/plans.

AUTH: All except /health and /_test/* require Authorization: Bearer <token>. Missing/unknown ->401 unauthenticated; known unauthorized caller ->403 forbidden. Feed publishes releases/advisories and exploits. Scanner scans. Teams read own deployments/exposures. Ops creates plans, changes deployments, rotates tokens, reads every deployment/exposure/advisory/summary. Team viewing another team's deployment gets404 not403.
POST /tokens ops: example {"team_id":"t1","token":"...","day":12}->200 {"token":{"team_id":"t1","day":12}}. Rotates feed/scanner/team token; identify exactly one caller via role or team_id. Unknown team404 not_found; any token ever held by any caller409 token_taken; old token then unknown; never repeat secret in response.
CONTRACT DECISION D1 for ambiguous wording "exactly one of role, feed or scanner, and team_id": accept exactly {role:"feed"|"scanner",token,day} OR {team_id,token,day}. Role response {"token":{"role":"feed"|"scanner","day":d}}. Reject mixed selectors/other role values/extra fields. This preserves example and named caller roles.

RELEASES: POST /releases feed {"package":"libz","version":"1.2.0","day":0}->201 {"release":{"package":"libz","version":"1.2.0","day":0}}. Package exists after release; duplicate pair409 already_released.

ADVISORIES: POST /advisories feed {"advisory_id":"A1","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"day":3}. ranges 1..10; severity int0..100, likelihood int0..1000 per mille; no release prerequisite. Known advisory id409 already_exists. ->201 {"advisory":{"advisory_id":"A1","package":"libz","ranges":[...],"severity":75,"likelihood":120,"published_day":3,"exploited_day":null}}.
POST /advisories/{advisory_id}/exploited feed {"day":9}->200 {"advisory":{..., "exploited_day":9}}; already flagged409 already_exploited. GET /advisories/{id} ops ->{"advisory":{...}}.

SCANS/DEPLOYMENTS:
POST /deployments/{deployment_id}/scans scanner {"day":4,"packages":[{"package":"libz","version":"1.0.0"}]}->200 {"deployment":{...}}. Replaces entire package list; empty clears. Duplicate package422. Unreleased pair409 unknown_release.
GET /deployments/{id} team-own/ops ->{"deployment":{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3],"packages":[{"package":"libz","version":"1.0.0"}],"last_scan_day":4}}. Packages sorted; last_scan_day null before any scan.
POST /deployments/{id}/changes ops {"day":20,"criticality":5,"windows":[1,4]}->200 {"deployment":{...}}. day plus >=1 of criticality/windows; same validation. Values apply from change day to record, weights, subsequently requested plans. Existing fix_by unchanged. Scanner reports first day software changes following planned upgrades OR independent deployment.

EXPOSURES: One current deployment/advisory pair. Opens when matching starts via scan or advisory publication; closes when no match. Reopen is new episode. A scan that remains vulnerable preserves existing open episode/fix_by and shows current version.
{"deployment_id":"d1","advisory_id":"A1","package":"libz","version":"1.0.0","opened_day":4,"fix_by":34,"exploited":false,"overdue":false}
fix_by=opened_day+7 if severity>=90, +30 if70..89,+90 if40..69,+180 otherwise. exploited true after advisory flagged. overdue iff highest accepted day>fix_by.
GET /exposures team-own/ops ->{"exposures":[...],"has_more":bool}, current open only sorted deployment_id then advisory_id. Query optional deployment_id filter (unknown or hidden404), limit int1..500 default100 (bad422), after "<deployment_id>/<advisory_id>" exactly two syntactically valid ids or422; resume strict lexicographic tuple greater than cursor. has_more for filtered result beyond page.

PLANS: POST /plans ops {"day":7,"slots":12}->201 {"plan":{"day":7,"slots":12,"upgrades":[{"deployment_id":"d1","package":"libz","version":"1.2.0"}]}}. slots int0..1000. Enforce invariants 3/4, one plan/day, duplicate409 already_planned. Upgrade closes given exposure if target outside all ranges of that advisory. Plans do not change running packages. Team carries them out that day and scanner then reports.
Starting policy allowed: rank open exposures on eligible deployments with at least one released newer version outside advisory ranges by weight(day) descending, tie deployment_id then advisory_id ascending. Take ranked exposures, add upgrade only if no deployment/package upgrade yet; choose oldest newer released version outside that advisory's ranges. Stop at slots or end. Better policy allowed, lower quarter loss desirable.

RISK/SUMMARY:
weight(day)=deployment criticality on day * severity * (10 if exploited_day is not null and <=day else1) * (5 if day>fix_by else1). Integer exact.
GET /summary ops ->{"day":41,"open_exposures":212,"overdue":9,"exploited_open":14,"risk":187400}, evaluated at highest accepted day; counts as named; risk sum open weights. Quarter loss sum daily post-plan exposure weights.

RETRIES: Every POST /releases, /advisories, /advisories/{id}/exploited, /deployments/{id}/scans, /deployments/{id}/changes, /tokens, /plans requires Idempotency-Key length1..200; missing/invalid422. Caller-scoped identity survives token changes. Same key+same body+same path returns exact original status/body with no repeated effect, including refusal. Different body or path409 idempotency_key_reuse. Replay recognized before stale check, but after auth/permission/path/body. Cache completed responses durably across restart. Domain rejection must not advance day. Concurrent duplicates must linearize. Content-equivalent JSON bodies may use canonical representation (D2); cache post-body/key-validation refusals, including stale/state failures, because earlier checks take precedence.

STATE TRANSFER: GET /_test/export unauthenticated returns own JSON document covering reset teams/deployments/tokens, every release/advisory/scan/change/token rotation/exposure/plan, highest day and completed retry responses. POST /_test/import restores equivalent behavior ->204. Non-produced document422 with atomic no change. Own format unrestricted; validate envelope and internal structure/invariants, preserve all observable history/idempotency and old-token reservations; no runtime networking required.

COORDINATION/GATE: engineer commits complete runnable stage, sends full commit and reproducible local check evidence. Reviewer independently verifies EXACT commit, clean Docker build, limits, behavior, 50-way concurrency, abrupt restart durability, export/import equivalence and bounded-volume performance, one check at a time. Return failures with revision/input/expected/observed/reproduction; engineer fixes, commits, reviewer rechecks. Preserve failed evidence and decisions. After two evidence-backed failures of same issue revisit contract/decomposition before retry. Lead records evidence-based PASS or BLOCKED, exact full revision, checks/limitations/handoffs in BAND. No human hints, approvals or reruns.
