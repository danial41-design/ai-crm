# Production Operations Runbook

## Release gate

A release is eligible only after backend lint/typecheck/tests, PostgreSQL migrations,
frontend lint/typecheck/build, secret scan, dependency audit (`pip-audit` and
`npm audit`), the explicit security regression suite, Playwright E2E, k6 thresholds,
production image builds and the backup/restore drill pass. A dependency advisory is a
release blocker: pins must be wide enough to admit the fixed version. Tagged releases publish backend and frontend
images to GHCR; deployment to a target host remains an explicit environment-owned step.

## Configuration and secrets

- Set `APP_ENV=production` and a unique random `JWT_SECRET` of at least 32 characters.
- Keep database, Redis, provider and registry credentials in the deployment secret store.
- Restrict `CORS_ORIGINS` to exact HTTPS origins.
- Never put `.env`, tokens, message bodies or integration credentials in Git or logs.
- Rotate JWT/provider credentials after suspected disclosure and invalidate affected
  sessions at the deployment layer.

## Messaging channels (WAHA)

The channel API key is never stored by the CRM. `Settings → Integrations` records a
*reference* (`credential_ref = env:WAHA_API_KEY`) and the server dereferences it from
its own environment at send time, so a database dump contains no channel credential.

1. Provide the key to the deployment as an environment variable and point
   `credential_ref` at that variable's name. Per-tenant keys need per-tenant variable
   names (`env:WAHA_API_KEY_ACME`).
2. Connecting returns a webhook path and a token **once**. Store the token in WAHA's
   webhook `customHeaders` as `X-Webhook-Token`; it is kept in the CRM only as a hash
   and cannot be read back. A lost token is replaced by reconnecting the channel.
3. The webhook derives the tenant from the authenticated integration row, never from
   the request body, and runs under the authority of the membership that connected the
   channel. Disabling that person stops inbound ingest and surfaces the reason on the
   integration card — reconnect as an active member to resume.
4. `Проверить` calls the provider and records whether the session can actually send.
   `HTTP 201` from WAHA means accepted, not delivered, so the session is re-checked
   immediately before every send.

Outbound sending is deliberately synchronous: the provider call happens before the row
is written, so a failed send leaves no history. The reverse window — delivered but not
recorded — is logged as `message_sent_but_not_recorded` with the provider id.

### Funnel automation workflow

1. In `Settings → Воронки`, create a lead funnel and mark the one that receives new
   inbound WAHA contacts as default.
2. Add stages. Adjacent stages receive explicit two-way FSM transitions; any other
   automatic target is added as an explicit transition when its rule is saved.
3. Create an inbound WhatsApp rule for a source stage. The optional AI prompt is the
   bounded policy for that stage; the model cannot choose a tenant, contact or tool.
4. An authenticated inbound message is deduplicated, stored, attached to a contact and
   lead, and emitted through the outbox. The worker revalidates the automation owner,
   RBAC, tenant and FSM before replying or moving the card.
5. Use `Остановить AI` in the client drawer for operator takeover. The action rechecks
   this flag immediately before calling the model; manual messages remain available.

An AI provider outage, revoked permission, disconnected WAHA session or denied FSM edge
records a failed/paused automation result rather than claiming that a message was sent
or moving the card optimistically.

## Health and observability

- `/health` proves that the process answers.
- `/ready` checks PostgreSQL and Redis and must be the load-balancer readiness probe.
- `/metrics` exposes bounded Prometheus counters and request-duration summaries. Metric
  labels use registered route templates, never tenant/entity IDs.
- Structured request logs contain `request_id`; AI execution and mutation logs correlate
  execution/tool/audit IDs. Sensitive keys are recursively redacted.

`/metrics` also exposes pipeline gauges backed by database state, so the alerts below
have real series behind them:

| Series | Alert on |
|---|---|
| `crm_outbox_backlog_seconds` | Sustained growth — the relay is not draining events |
| `crm_outbox_events{state="FAILED"}` | Any non-zero value; those events are parked |
| `crm_automation_executions{state="FAILED"}` | Rate increase, and `PRINCIPAL_UNAVAILABLE` in the execution history |
| `crm_pending_actions{state="EXPIRED"}` | Spikes — users are abandoning confirmations |
| `crm_ai_executions{state="FAILED"}` | Rate increase, often a provider outage |

Also alert on sustained readiness failures, 5xx rate, request latency, worker health and
FSM denial spikes. The HTTP counters are in-process and per worker, so production
monitoring must aggregate across workers; the pipeline gauges read shared state and are
identical from every worker. A scrape degrades to HTTP metrics only if the database is
unreachable, rather than failing outright.

## Database migration

Before rollout, back up the database and run `alembic upgrade head` as a one-off release
step. Do not allow multiple web workers to race migrations. Test downgrade/forward paths
in staging when a migration provides a downgrade; data-destructive rollbacks require a
restore plan.

## Backup and restore

Use a synchronous PostgreSQL URL (`postgresql://...`) with the scripts:

```bash
DATABASE_URL=postgresql://... BACKUP_PATH=/secure/crm.dump ./scripts/backup.sh
ALLOW_DESTRUCTIVE_RESTORE=true DATABASE_URL=postgresql://... \
  BACKUP_PATH=/secure/crm.dump ./scripts/restore.sh
```

Backups are written atomically, permissioned to the owner, checked by `pg_restore --list`
and accompanied by SHA-256. Encrypt backup storage, apply retention, replicate off-site
and run a restore drill against a disposable database at least monthly. Never test restore
against production.

## Incident and rollback

1. Stop or drain mutation traffic while preserving logs and database evidence.
2. Record the release/image digest, request IDs and affected tenant/time window.
3. Roll back application images only when the current schema is compatible.
4. For incompatible/data-corrupting incidents, create a fresh database and restore the
   last verified backup; do not overwrite the only production copy.
5. Re-run readiness and tenant/HITL smoke tests before reopening traffic.
6. Rotate exposed secrets and document timeline, impact and prevention actions.

## Current deployment boundary

Compose provides production images and internal PostgreSQL/Redis networking. TLS,
reverse proxy, managed secret storage, encrypted backup destination, registry retention,
central metrics/log storage and alert routing are environment-specific and must be
configured before public launch.
