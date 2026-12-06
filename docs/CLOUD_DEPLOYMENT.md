# Always-on cloud collection

The GitHub repository stores source code; it does not run the collector. Local shutdown/sleep interrupts observation. An always-on cloud instance runs independently of the laptop, subject to provider, network, market-API and storage availability.

**Current delivery status:** the deployment blueprint and supervisor are implemented and locally verified. A cloud account connection and owner-approved spending budget are still required. No cloud resource, hosted URL or cloud uptime is claimed by this document.

## Proposed deployment

One paid Render Python web service runs the protected dashboard and a supervised public-data/paper worker on the same persistent disk. One instance owns SQLite; workers are not horizontally replicated. This avoids a shared-disk dependency between separately billed web and background services. Render supplies the public HTTPS endpoint.

The [current official price](https://render.com/pricing.md#compute), checked December 6, 2026, is $7/month for the `0.5c-512mb` service and $0.25/GB/month for disk. The blueprint requests 3 GB: **$7.75/month before taxes and excess usage**. Hobby includes 5 GB of outbound bandwidth. This is an estimate, not a hard billing cap; review workspace billing/usage controls before approval. Extra databases, extra instances and automatic deploys are not requested. [Free instances](https://render.com/docs/free.md) sleep and do not provide the persistent-disk behavior this study needs.

`render.yaml` is JSON-formatted YAML, checked against Render's [official schema](https://render.com/schema/render.yaml.json). It uses the latest supported Python 3.12 patch via `.python-version`, one paid instance, a 3 GB disk at `/var/data`, an anonymous minimal `/healthz` endpoint, and a generated dashboard password. There are no wallet, trading, model or cloud API keys in source control.

## Deploy after account and budget approval

1. Connect the Render account to the assistant or sign in to [Render](https://dashboard.render.com/). No token should be pasted into chat.
2. Create a Blueprint from `JyLiu-0609/polymarket-implication-lab`, branch `main`, using `render.yaml`. Review the service, region, disk and price before provisioning. Preserve existing services if a name collides.
3. Read `DASHBOARD_PASSWORD` from the service's Environment settings. Open its HTTPS URL and sign in with user **lab** and that generated password. The assistant does not need to see or print the password.
4. Check the Render health/deploy logs and dashboard: location must say 云端采集; worker heartbeat, current market metadata and real depth samples must advance. A healthy HTTP page alone is not proof that collection works.
5. Restart the service once. Confirm the same active study ID, original end time, account balances and earlier observations remain, followed by new samples. Only after these checks should the local worker be stopped. Keep local and cloud studies separately labeled; do not add their paper P&L together.

The initial cloud study is a **new forward study**, with independently fetched rules and a new clock. Local history is retained locally; it is not silently uploaded or relabeled as cloud coverage. An explicitly requested migration should first stop the source collector and take a consistent SQLite/tape backup.

## Runtime behavior

Start command: `python -m polyarb.cloud`. The service requires `DASHBOARD_PASSWORD` and a writable persistent `POLYARB_DATA_DIR`; it fails closed without the password. Local smoke tests can use a temporary directory and a loopback server.

- HTTP/UI is read-only, protected by Basic authentication behind the provider's HTTPS proxy. Anonymous `/healthz` reveals service liveness only. Scan/stop mutation endpoints are disabled on the hosted dashboard. Control the service through the owner dashboard/console.
- The supervisor keeps one worker and one web process. An interrupted worker resumes the same study without extending its frozen horizon; retries back off. SIGTERM/SIGINT requests graceful shutdown. SQLite and raw evidence remain on disk.
- Each study lasts 72 hours by default. On completion, a **new, separately named and reviewed** study starts. The dashboard shows the active period, not a combined return across reset paper accounts. Completed reports and tapes remain under `studies/<period>/forward/`. No history is deleted by rollover.
- Per-study evidence caps remain enforced. The supervisor also caps total persistent data at approximately 2.5 GiB. Reaching a cap pauses collection and records the reason; it does not silently discard older evidence. Provider storage, backups and regular archival remain operator responsibilities.
- Public API outages, old depth, changed rules, missing fees and unavailable constraints continue to block quoting. A cloud region does not guarantee executable quotes. Public data plus paper execution remain the only trading behavior.

Settings are environment variables: `POLYARB_DATA_DIR` (default `/var/data`), `POLYARB_STUDY_HOURS` (72), `POLYARB_INTERVAL_SECONDS` (10), `POLYARB_STORAGE_LIMIT_BYTES` (2621440000), `PORT` (10000), `DASHBOARD_USER` (lab), and `DASHBOARD_PASSWORD` (required). They contain no real-funds credentials. Study configuration/horizon is frozen when that study starts.

## Verification and recovery

`python scripts/check_hosted_web.py` verifies auth, anonymous health and read-only endpoints locally. `python -m unittest discover -s tests -v` checks path boundaries, unchanged resume horizons and the supervisor's restart behavior. `python scripts/check_dashboard.py` uses an isolated headless Chrome profile; it never controls a user's browser profile. It requires Chrome and the optional `websocket-client` dependency. `--url http://127.0.0.1:8765 --screenshots local/ui-check` additionally checks a running real-data dashboard.

Persistent files are under `/var/data/cloud_status.json` and `/var/data/studies/`. The current study path is recorded as `active_study`. In the provider console, inspect it with `python -m polyarb --data-dir /var/data/studies/PERIOD forward status`. Reports distinguish connected sampled time, invalid quotes, observed opportunities, paper fills, unpaired exposure, marks and realized P&L. A server restart does not fill missing historical order books.

To pause collection, gracefully stop the worker/service or set its study's `forward_stop` control from the provider console. An explicit study stop remains paused until the owner resumes it. To stop costs, suspend/delete the service and handle retained disk resources according to the provider's billing terms; stopping a worker inside a running paid service does not stop service charges. Do not delete a disk before exporting the evidence you want to keep.
