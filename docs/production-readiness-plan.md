# Production Readiness Plan: TrueFit + Soro

**Release scope:** publish the TrueFit interview application and the Soro voice-agent SDK in the same release window. TrueFit is Soro's first production consumer; Soro must be installable and usable independently of the application.

**Status:** deployment configuration and the first durable evaluation worker are implemented. The remaining gates below are work required before calling the combined release production-ready.

## Release architecture

```text
Browser ── HTTPS / WSS ── Nginx ── FastAPI ── Soro runtime ── realtime provider
                                  │
                                  ├── PostgreSQL (source of truth)
                                  ├── Redis (cache and domain event stream)
                                  └── Evaluation worker ── Gemini structured evaluation
                                                           └── GCS report artifact
Soro SDK: independently built, checked, signed, and published as a Python package
```

PostgreSQL owns interview completion state. The evaluation worker scans for completed interviews without a persisted evaluation, so a process restart or a missed Redis notification does not drop the work. The worker uses a PostgreSQL advisory lock to keep one evaluator active per database. A completed interview can therefore return to the candidate promptly while its scorecard is generated asynchronously.

## Work delivered in this readiness pass

- Standardized backend and frontend configuration templates as `.env.example`; deployment, local setup, Windows setup, CI, and docs use those paths.
- Added a production environment validator. It checks required app, database, auth, Firebase, storage, and frontend settings before deploy and creates Vite's production build environment from the protected backend and frontend environment files.
- Changed the frontend's empty API and WebSocket URL defaults to the current page origin, so the same build works behind the production reverse proxy.
- Made health checks validate database, Redis, evaluation-provider configuration, and configured object storage.
- Made deploy fail when Redis, API dependency health, Nginx, or the required evaluation worker is unavailable.
- Bound Uvicorn to loopback and stopped provisioning a public firewall rule for port 8000; the GCP setup warns if the legacy rule still exists.
- Repaired the GCP setup script's CRLF line endings, which made Bash reject the script before it could provision a VM.
- Added a database-backed evaluation worker. It retries completed sessions after transient failures/restarts, stores structured scores, report JSON, and a linked report asset, and marks the interview evaluated only after persistence.
- Added an authorized `202 processing` response for the by-interview evaluation endpoint so clients can poll without treating the pending state as a missing record.
- Deployment installs and supervises the evaluator with systemd.
- The TrueFit production requirements now install only Soro's active Gemini, OpenAI, WebRTC, and VAD extras; the heavier local Whisper/Piper composed stack remains an explicit opt-in.

## Release gates

### 1. Soro SDK release

Soro is the center of this release. Its versioned wheel must work in a clean environment without the TrueFit repository installed.

- Build the sdist and wheel from `packages/soro`; run package metadata checks and the clean-environment smoke test.
- Publish first to TestPyPI, install from TestPyPI in a clean environment, and run the documented examples and SDK tests against that installed wheel. Then publish the same immutable artifacts to PyPI.
- Pin the release version, Python support range, extras, model/system requirements, and migration policy. Publish checksums and a short changelog.
- Run contract tests for Gemini, OpenAI, fallback, and composed adapters. Keep paid-provider live checks opt-in, but record the latest successful live verification and supported model/protocol versions.
- Review OpenAPI and MCP connector trust boundaries: outbound host allowlists, private/link-local IP blocking, redirect handling, credential redaction, timeouts, tool permissions, and MCP server lifecycle.
- Document audio formats, interruption behavior, reconnect semantics, supported providers, local model setup, and operational limits from the public SDK surface.

### 2. TrueFit evaluation and interview workflow

- Verify the evaluator on a real completed interview and on a deliberately unavailable model. Confirm retries recover, the fallback result is visibly marked for human review, and duplicate worker starts do not create duplicate evaluations.
- Add persistent attempt counts, exponential backoff, and an operator-visible terminal failure state so a broken provider does not trigger unlimited retries without alerting.
- Add recruiter UI polling so reviewers can distinguish pending, ready, and failed evaluations. Keep the completed interview response independent from model latency.
- Verify scorecards and reports against rubric expectations. Store the prompt/model version and evaluation provenance, retain the transcript/report according to the product's retention policy, and require a human hiring decision.
- Remove or implement the remaining interview gaps that are launch-critical: report download delivery, actual resume parsing, and any workflows promised in the launch UI.

### 3. Production operations and security

- Configure the production `.env` from the secret manager or existing protected deployment secret source. Never copy placeholder values into a running service. Confirm Firebase web settings, Gemini key, PostgreSQL URL, Redis URL, GCS bucket/permissions, TURN credentials, and distinct random signing secrets.
- Configure a real domain, HTTPS/WSS certificates, renewal, and secure proxy headers. Restrict firewall access to 80/443 and required administrative paths; do not expose the API port publicly.
- Use a managed PostgreSQL service or document database backups, point-in-time recovery, restore drills, connection limits, and schema migration ownership. Avoid relying on `create_all` as the production schema upgrade mechanism.
- Enable Redis persistence or use a managed Redis service; set resource limits and access controls. The evaluator does not depend on Redis for durable work discovery.
- Add structured logs, request/session correlation IDs, error reporting, and alerts for worker failures/backlog, API health, provider error rates, Redis, database, and storage.
- Set data retention, candidate notice/consent, access auditing, and incident response procedures before real candidate data is processed.

### 4. Release execution

1. Run CI on the release commit and inspect the Python, Soro, frontend, and deployment-script results.
2. Publish and verify the Soro package from the built artifact.
3. Deploy TrueFit to a staging environment with production-equivalent DB, Redis, GCS, Firebase, TURN, and HTTPS settings.
4. Exercise sign-in, job/application setup, a complete WebRTC interview, evaluation polling, scorecard authorization, report retrieval, worker restart recovery, and provider outage recovery.
5. Back up the database; deploy production; run the same smoke journey and watch health/worker metrics.
6. Tag the combined app release and Soro package release, publish release notes, and maintain a tested rollback path for both code and database schema.

## Current limits to resolve before the production-ready claim

- The evaluation worker currently retries by polling with a fixed interval and logs errors; it has no persisted attempt/backoff state or alert integration.
- Reports are generated as JSON, not a rendered PDF. GCS/local artifact storage is supported by the worker, but access/download delivery needs a full production path and authorization review.
- The API's health endpoint checks dependency availability/configuration, but it does not yet run a live model request. Provider credentials can be syntactically present and still be rejected.
- The deploy script currently configures HTTP Nginx. A production domain and TLS termination must be configured before exposing candidate data.
- OpenAI realtime has not had a live verification run per the SDK assessment. Soro release notes must accurately state that limit until verified.
- Soro has no non-interview production consumer yet. Treat this as an SDK launch with TrueFit as its reference app; do not claim broad cross-domain production proof.
