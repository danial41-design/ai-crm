# Implementation Plan — `step.md` Baseline

Статус: active implementation plan. Единственный implementation scope и порядок фаз
определяются `docs/step.md`. PHASE 0-документы остаются архитектурным source of truth
в порядке приоритетов, заданном разделом 0 `step.md`.

## 1. Repository audit

Репозиторий уже содержит рабочий monorepo baseline: FastAPI, Next.js, PostgreSQL,
Redis, Celery, Alembic, CRM models/services, AI Registry/HITL и Docker. Поэтому
требование «с нуля» интерпретируется как достижение целевого контракта, а не удаление
работающего кода. Это следует правилам minimal change, reuse и no unrelated cleanup.

Текущие существенные отклонения от `step.md`:

- часть feature modules объединена в `entities`, а модели находятся в одном файле;
- отсутствуют durable AI conversation/execution models и LangGraph orchestration;
- Outbox model существует, но publisher/dispatcher отсутствуют;
- Celery worker является entry-point stub и не исполняет automation flow;
- отсутствуют IdempotencyKey, ExecutionLedger, AutomationExecution и AutonomyPolicy;
- SSE содержит только два демонстрационных lifecycle events без resume;
- frontend pages существуют, но Kanban, CRUD, SSE status и HITL modal неполны;
- Playwright E2E отсутствует, k6 smoke не включён в обязательный CI gate;
- observability, deployment и recovery не доведены до production hardening.

Эти gaps выполняются только в назначенной им фазе.

## 2. Architecture decisions and conflicts

1. **Нумерация фаз.** Используется PHASE 1–10 из раздела 30 `step.md`.
   `docs/phases.md` не определяет порядок дальнейшей реализации.
2. **Existing code vs “from scratch”.** Существующие корректные модули расширяются;
   массовая перестройка запрещена scope-discipline правилами.
3. **LangGraph vs dependency discipline.** LangGraph рассматривается только в PHASE 6.
   Перед добавлением требуется ADR с доказанной необходимостью.
4. **Feature modules vs giant models file.** Разделение выполняется лишь когда текущая
   фаза требует отдельной ответственности; механический рефакторинг не является gate.
5. **Strict `Any` ban.** `Any` допускается только на явно динамических JSON boundaries
   с последующей Pydantic validation; новые невалидируемые business payload запрещены.
6. **Celery/SAQ.** Используется уже выбранный Celery согласно `step.md` baseline.

## 3. Target directory tree

```text
crm-ai/
├── backend/
│   ├── alembic/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   ├── shared/
│   │   ├── modules/
│   │   │   ├── auth/
│   │   │   ├── organizations/
│   │   │   ├── memberships/
│   │   │   ├── contacts/
│   │   │   ├── companies/
│   │   │   ├── leads/
│   │   │   ├── deals/
│   │   │   ├── pipelines/
│   │   │   ├── services/
│   │   │   ├── tasks/
│   │   │   ├── calendar/
│   │   │   ├── messages/
│   │   │   ├── automations/
│   │   │   ├── custom_fields/
│   │   │   ├── analytics/
│   │   │   ├── audit/
│   │   │   ├── ai_agent/
│   │   │   ├── onboarding/
│   │   │   ├── hitl/
│   │   │   └── outbox/
│   │   ├── main.py
│   │   └── worker.py
│   ├── tests/
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── app/
│   │   ├── components/
│   │   ├── features/
│   │   ├── lib/
│   │   └── types/
│   ├── Dockerfile
│   └── package.json
├── docker/
│   ├── docker-compose.yml
│   └── docker-compose.prod.yml
├── docs/
│   ├── decisions/
│   ├── api/
│   ├── implementation-plan.md
│   └── architecture specifications
├── scripts/
├── tests/
│   ├── e2e/
│   └── load/
├── ai_training/          # создаётся только когда PHASE 6 требует eval assets
└── .github/workflows/
```

Пустые каталоги и speculative abstractions заранее не создаются.

## 4. Missing models required by `step.md`

| Model | Required phase | Current state |
|---|---:|---|
| ToolExecution / AIToolExecution | 6 | Missing; tool results embedded in AIActivity |
| IdempotencyKey | 4/8 | Missing |
| ExecutionLedger | 6/8 | Missing |
| AutomationExecution | 8 | Missing |
| Conversation | 6 | Missing |
| ConversationMessage | 6 | Missing |
| AIExecution | 6 | Missing |
| PendingTask | 6 | Missing |
| AutonomyPolicy | 4 | Missing |
| OutboxEvent | 3/8 | Model exists; delivery flow missing |

Naming differences requiring a later compatibility decision: `Event` vs
`CalendarEvent`, `CustomField` vs `CustomFieldDefinition`.

## 5. Phase 1 API contracts

PHASE 1 exposes only infrastructure contracts:

### `GET /health`

Liveness check. It does not query external dependencies.

```json
{"status":"ok"}
```

### `GET /ready`

Readiness check. It verifies PostgreSQL and Redis connectivity.

Success (`200`):

```json
{"status":"ready","postgres":"ok","redis":"ok"}
```

Failure (`503`): standard non-secret error payload with `status: not_ready` and
dependency states. Raw credentials, connection strings and stack traces are omitted.

### `GET /openapi.json` and `GET /docs`

Framework-generated API contract and interactive documentation.

Every HTTP response includes `x-request-id`; structured request logs contain the same
identifier without authorization headers or request bodies.

## 6. Sequential implementation phases

### PHASE 1 — Foundation

Monorepo, Docker, PostgreSQL, Redis, FastAPI, Next.js, SQLAlchemy, Alembic, config,
structured logging, liveness/readiness and build gates.

### PHASE 2 — Identity + Tenancy

User, Organization, Membership, JWT, TenantContext, ActorContext, centralized RBAC and
cross-tenant tests.

### PHASE 3 — CRM Core

Contacts, Companies, Leads, Deals, Pipelines, Stages, FSM, Custom Fields and atomic
`move_lead` with AuditLog/Outbox.

### PHASE 4 — HITL

PendingAction, expiry, confirmation, revalidation, idempotency and bulk safeguards.

### PHASE 5 — Tool Registry

Versioned typed descriptors, policy gate, executor and complete allowlisted tools.

### PHASE 6 — AI

Conversation/execution state, planner, clarification, tool execution, result composer,
SSE and evals.

### PHASE 7 — AI Onboarding

Typed blueprint, immutable preview/hash, PendingAction and atomic apply.

### PHASE 8 — Worker + Automations

Redis state, Celery, transactional Outbox, AutomationExecution, ExecutionLedger and
idempotent delayed actions.

### PHASE 9 — Frontend

Landing, onboarding, dashboard, Kanban, Cmd+K, AI Sidebar, SSE and HITL UI.

### PHASE 10 — Production Hardening

Security/E2E/load tests, observability, CI/CD, backups, recovery and deployment docs.

## 7. Phase gate policy

Only the earliest incomplete phase may receive implementation changes. At the end of
each phase record implemented scope, tests, security checks, decisions, limitations and
the next phase. A failed lint/typecheck/test/build gate blocks progression.

## 8. Current phase status

### PHASE 1 — COMPLETE

**Implemented:** monorepo foundation, Docker services, PostgreSQL/Redis readiness,
FastAPI/Next.js builds, SQLAlchemy/Alembic configuration, structured JSON logging,
request correlation and container healthchecks.

**Gate resolution:** repository-wide strict mypy errors were corrected with
behavior-neutral annotations and variable narrowing. Ruff, mypy, pytest, frontend
lint/typecheck/build, image builds and runtime health checks pass.

### PHASE 2 — COMPLETE

**Implemented:**

- global User identity, Organization and active OrganizationMembership resolution;
- Argon2 password hashing and signed access JWT with required subject, membership,
  issuer, audience, issued-at, expiry and token-type claims;
- immutable server-derived `TenantContext` and `ActorContext`;
- membership selection on login with ownership and active-status validation;
- centralized stable permission catalog and default OWNER, ADMIN, MANAGER and EMPLOYEE
  role grants;
- OWNER assignment and registration AuditLog in the organization creation transaction;
- backend-derived tenant/RBAC dependency for protected routes.

**Tests:** 14 passed, including RBAC deny/wildcard behavior, default role provisioning,
required JWT claims, forged organization ID, foreign membership rejection and existing
cross-tenant CRM read/move checks.

**Security checks:** organization authority is absent from trusted JWT inputs and is
always derived from the authenticated membership; a membership must belong to the JWT
subject and be active; an injected organization claim is ignored; missing permission
fails closed.

**Architecture decisions:** the permission catalog is global and immutable by key;
roles are organization-scoped; OWNER uses the explicit wildcard grant; `ActorContext`
exposes a derived `TenantContext` without accepting tenant data from clients.

**Known limitations:** record-level A/S scoping belongs to tenant-scoped CRM
repositories in PHASE 3. Refresh/revocation, rate limits and production token lifecycle
hardening remain in the production security phase defined by `step.md`.

**Passing checks:** Ruff pass; strict mypy pass (36 source files); pytest 14 passed;
frontend ESLint pass; frontend TypeScript pass; Next.js production build pass; backend
image build pass; Alembic upgrade smoke pass.

### PHASE 3 — COMPLETE

**Implemented:**

- tenant-scoped Contacts, Companies, Leads and Deals with validated organization-local
  relations;
- organization-scoped Pipelines and Stages for lead/deal entity types;
- configurable explicit PipelineTransition list/create API;
- fail-closed FSM: a lead can move only through an enabled explicit transition;
- `move_lead` row lock, expected-version check, record scope, FSM validation and atomic
  lead version/update plus AuditLog commit;
- centralized ALL/ASSIGNED record scope derived from RBAC roles and applied to Leads,
  Contacts, Companies and Deals;
- Employee creation/assignment safeguards and active tenant-membership validation;
- tenant Custom Field definitions with required/type/select-option validation for JSONB
  Lead/Contact/Company/Deal data;
- company responsibility field and Alembic migration `0003_company_responsible`;
- optimistic version validation for versioned generic CRM updates when supplied.

**Tests:** 18 passed. Phase 3 coverage includes explicit-FSM denial/success, atomic audit
results, lead version changes, assigned-only Lead and Contact visibility,
cross-tenant Contact→Company rejection, cross-tenant transition rejection, and required,
invalid and valid custom-field data.

**Security checks:** tenant predicates are applied before entity return; cross-tenant
relations fail without revealing target data; restricted actors cannot assign records to
another membership; an absent FSM edge denies movement; denied movement creates neither
a business mutation nor an AuditLog.

**Architecture decisions:** PipelineTransition belongs to its source pipeline and may
target another same-tenant pipeline only when both pipelines have the same entity type.
Transitions are explicit edges; an empty transition set is deny-all, not allow-all.
Generic repository/service abstractions were not introduced because `step.md` forbids
them without a concrete need.

**Known limitations:** transition-condition DSL is not exposed until a defined policy
language exists. HITL/autonomy, idempotency and confirmation-time revalidation belong to
PHASE 4; AIActivity/tool binding and transactional outbox delivery remain in their later
documented phases.

**Passing checks:** Ruff pass; strict mypy pass (37 source files); pytest 18 passed;
Alembic PostgreSQL upgrade pass; OpenAPI CRM route smoke pass; frontend ESLint pass;
frontend TypeScript pass; Next.js production build pass; backend image build pass.

### PHASE 4 — COMPLETE

**Implemented:** durable PendingAction protocol with normalized payload hash, immutable
preview, actor/tenant/tool-version binding, expiry, cancellation and explicit state
machine; confirmation-time permission, membership, object-version, FSM and bulk-set
revalidation; idempotency-key replay/conflict behavior; atomic claim/success/failure
handling; bounded bulk safeguards and policy-bound autonomy checks.

**Security checks:** LLM arguments cannot provide actor or organization authority;
confirmation references the stored action and cannot replace arguments; cross-user and
cross-tenant confirmation fails closed; expired, cancelled, stale and already-resolved
actions never mutate CRM data; destructive and bulk operations always require HITL.

**Passing checks at the PHASE 4 gate:** Ruff pass; strict mypy pass (43 source files);
pytest 46 passed; Alembic migration `0004_hitl_pending_actions` verified.

### PHASE 5 — COMPLETE

**Implemented:**

- complete versioned allowlist for 57 READ/CREATE/UPDATE/MOVE/DELETE/BULK CRM tools;
- immutable descriptors with typed Pydantic v2 input/output schemas, permissions, risk,
  confirmation, tenant, audit, idempotency, timeout, retry and service-handler metadata;
- strict unknown-field rejection and a common validated invocation/result envelope;
- startup validation for duplicate/active versions, permissions, schemas, unsafe
  risk-confirmation combinations, timeout and importable callable service bindings;
- centralized server-side policy gate before preview or execution;
- thin executor that performs validation and dispatch only; SQL and business mutation
  logic reside in tenant/RBAC-aware application services;
- specialized services for employee lifecycle, messages, templates, deal movement,
  bulk lead operations and pipeline/stage update/delete safeguards;
- explicit fail-closed FSM enforcement for individual and bulk lead/deal movement;
- registry discovery endpoint returns only tools permitted for the authenticated actor.

**Tests:** 50 passed. PHASE 5 coverage includes complete registry inventory and metadata,
strict rejection of unknown/server-context arguments, fail-closed startup validation,
callable handler binding, risk/confirmation invariants, policy denial before service
execution, READ execution, HITL preview/confirmation and bulk drift/FSM/replay cases.

**Security checks:** actor and tenant are derived only from server context; adapters do
not contain ORM queries; cross-tenant and assigned-record scopes remain enforced by
services; arbitrary SQL/filter expressions and generic entity bulk mutation are absent;
all mutating classes are routed through HITL according to their server registry policy.

**Architecture decisions:** service handler names are import-validated at startup while
the executor retains explicit dispatch for dependency clarity; tool schema changes use
semantic versions; retry policy is safe-transient for reads and never blind-retries
mutations; durable conversation/tool-execution orchestration remains PHASE 6 scope.

**Known limitations:** messaging bulk send intentionally fails with
`INTEGRATION_UNAVAILABLE` until an integration is configured in its documented later
phase. Conversation, AIExecution/ToolExecution persistence, planner/result composer and
resumable SSE belong to PHASE 6 and have not been implemented here.

**Passing checks:** Ruff pass; strict mypy pass (49 source files); pytest 50 passed;
Alembic PostgreSQL upgrade pass; frontend ESLint and TypeScript pass; Next.js production
build pass; backend image build pass; `git diff --check` pass.

The PHASE 6–8 implementations were added after this gate; their detailed status belongs
to their own delivery records.

### PHASE 9 — COMPLETE

**Implemented:**

- production-built responsive Landing with Hero, feature overview, CRM preview, CTA,
  animated loss calculator and authenticated onboarding hand-off;
- AI onboarding UI with all documented quick templates, typed backend preview,
  validation errors/warnings, explicit Apply and cancellation with zero implicit CRM
  mutation;
- tenant-data Dashboard with backend analytics, live pipeline/stage counts, recent AI
  conversations, overdue-task notification and pending HITL summary;
- drag-and-drop Lead Kanban based on `@dnd-kit`, using the registered `move_lead` tool
  so tenant/RBAC/FSM/HITL policy stays server-side; no optimistic successful move;
- shared Cmd+K command surface, collapsible AI Sidebar and full AI workspace using the
  same conversation/command endpoint;
- authenticated SSE client for all documented event names with monotonic event IDs,
  terminal-event validation and bounded reconnect/resume through `Last-Event-ID`;
- shared HITL modal bound only to `pending_action_id` and `expected_version`, with
  immutable preview, warnings, expiry, confirm/cancel and backend error handling;
- centralized strict frontend API contracts and nested backend-error extraction.

**Security checks:** the frontend never sends actor or organization authority; Kanban
does not call a client-side movement rule or mutate its card before backend success;
confirmation cannot submit replacement arguments; failed command/tool/confirmation
responses are shown as failures and never converted into success wording.

**Architecture decisions:** Cmd+K, Sidebar and `/ai` reuse one assistant component;
Kanban uses the Tool Registry path because it is the existing backend entry point that
applies the same `LeadService.move` invariants plus HITL. The public landing stores only
an onboarding description draft and requires authentication before the tenant-scoped
preview API is called.

**Known limitations:** the current backend `POST /ai/commands` returns after its graph
pass, so the frontend replays persisted SSE events immediately after that response. The
client supports reconnect/resume, but truly concurrent progress display would require
the command endpoint to enqueue and return `execution_id` before execution, which is a
backend orchestration contract change outside PHASE 9. Playwright E2E automation and
load/accessibility suites remain PHASE 10 scope.

**Passing checks:** frontend ESLint pass; strict TypeScript pass; Next.js 16 production
build pass with 18 prerendered pages; browser smoke check of Landing pass with no console
errors; backend Ruff pass; strict mypy pass (68 source files); pytest 139 passed.

**Next phase:** PHASE 10 — Production Hardening.

### PHASE 10 — COMPLETE

**Implemented:**

- explicit security regression coverage for tenant/RBAC isolation, forged authority,
  cross-tenant tool calls, HITL expiry/replay/stale-version cases and worker isolation;
- Playwright E2E suites for onboarding, Kanban HITL confirm/cancel/replay, client
  creation and inbound messaging, plus k6 probe and authenticated-read scenarios with
  blocking latency/error/check thresholds;
- bounded Prometheus HTTP metrics, shared pipeline/outbox/automation/HITL/AI gauges,
  recursive structured-log secret redaction, request correlation and browser security
  headers;
- CI gates for Ruff, strict mypy, pytest, migrations, frontend lint/typecheck/build,
  dependency and secret scanning, security regressions, recovery drill and production
  image builds; release workflow publishes tagged backend/frontend images to GHCR;
- production Compose migration job, non-public PostgreSQL/Redis ports and a hard failure
  when the development JWT secret is used with `APP_ENV=production`;
- atomic verified PostgreSQL backups, checksummed destructive-restore guard and an
  operations runbook covering release, secrets, monitoring, migration, restore,
  incident response and deployment boundaries;
- release UX fixes: consistent `onAIcode` branding, authenticated landing redirect,
  readable/autoscrolling AI chat, loading states, debounced message filters, Kanban
  search, reply counter and smart same-day timestamps.

**Security checks:** mutation logs remain transactional; metric labels cannot contain
tenant/entity IDs; sensitive log keys are redacted recursively; the production runtime
does not accept the repository's development secret; internal data services are not
published by the production Compose override; restore requires an explicit destructive
flag and validates both checksum and archive before applying it.

**Passing checks:** actionlint pass; backend Ruff pass; strict mypy pass (76 source
files); pytest 193 passed; frontend ESLint pass; strict TypeScript pass; Next.js 16
production build pass; Playwright 6/6 passed; k6 100% checks, 0% request failures and
local p95 20.72 ms against a 500 ms threshold; disposable-database backup/restore drill
pass; production Compose validation pass.

**Known deployment boundary:** TLS/reverse proxy, managed secret storage, encrypted
off-site backup retention, central logs/metrics and alert routing are infrastructure
owner responsibilities and must be configured before public launch. Vector retrieval
and a tenant cache query surface are not implemented in the current product, so no
claim is made that PHASE 10 introduced those features merely to test them.

**Next phase:** none is defined by `docs/step.md`; PHASE 10 is its final implementation
phase.
