# Architecture — Universal AI-First CRM

Статус: PHASE 0 baseline. Этот документ описывает целевую архитектуру; реализация ещё не начата.

## Architecture drivers

1. Universal CRM Core + AI Configuration Layer.
2. Strict tenant isolation and centralized RBAC.
3. AI only orchestrates typed backend tools; business rules live in services.
4. Every mutation is explainable, auditable and transactionally safe.
5. Risk-based HITL is enforced by backend, not by prompt or frontend.
6. Modular monorepo with independently testable feature modules.

## System context

```mermaid
flowchart LR
    U[User] --> FE[Next.js Web App]
    FE -->|REST/OpenAPI| API[FastAPI API]
    FE <-->|SSE| STREAM[AI Stream]
    API --> MOD[CRM Feature Services]
    API --> ORCH[AI Orchestrator]
    ORCH --> REG[Tool Registry]
    REG --> GATE[RBAC + Tenant + HITL]
    GATE --> MOD
    MOD --> DB[(PostgreSQL + pgvector)]
    MOD --> REDIS[(Redis)]
    REDIS --> WORKER[Celery/SAQ Worker]
    WORKER --> MOD
    MOD --> AUDIT[AuditLog / AIActivity]
```

## Logical layers and ownership

| Layer | Responsibility | Must not do |
|---|---|---|
| Next.js UI | Forms, Kanban, dashboards, Cmd+K, HITL preview, SSE rendering | Enforce business rules or tenant security |
| API transport | Auth, schemas, OpenAPI, request context, response/error envelopes | Contain domain decisions |
| AI orchestrator | Intent, context, plan, clarification, tool selection, response synthesis | SQL, direct model mutation, arbitrary I/O |
| Tool Registry | Allowlist, typed contracts, permission/risk/audit metadata | Business logic or SQL |
| Policy gates | Tenant, RBAC, HITL, autonomous-policy validation | Trust client-supplied organization/confirmation |
| Domain services | Invariants, FSM, transaction boundaries, audit creation | Depend on LLM behavior |
| Repositories | Tenant-scoped persistence primitives | Infer actor/tenant from payload |
| Worker | Delays, retries, automation execution, outbox delivery | Execute unvalidated LLM plans |

## Backend module boundary

Каждый feature module имеет `router`, `schemas`, `service`, `repository`, `models`, `permissions` и при необходимости thin `tools` adapter. Разрешённые зависимости:

```mermaid
flowchart TD
    Router --> Schema
    Router --> Service
    ToolAdapter[Tool adapter] --> Service
    Service --> DomainPolicy[Domain policies / FSM]
    Service --> Repository
    Service --> AuditService
    Repository --> Models
    Service --> Outbox
    Outbox --> Worker
    AI[AI agent] --> ToolAdapter
```

Запрещены обратные зависимости `service → router`, `repository → AI`, `tool → repository/SQL`, а также импорт feature-private моделей между модулями. Межмодульное взаимодействие — через application service contracts и domain events.

## Dependency graph

| Component | Depends on | Used by |
|---|---|---|
| Auth context | JWT validation, user membership | Every protected endpoint/tool |
| Tenant context | Auth context | Repositories, RBAC, HITL |
| Permission service | Tenant context, RolePermission | API and tool policy gates |
| HITL service | Permission service, PendingAction store | Tool executor, onboarding, bulk flows |
| Tool Registry | Typed schemas, metadata | AI orchestrator |
| AI orchestrator | Context store, registry, SSE publisher | Cmd+K/sidebar/onboarding |
| Domain services | Tenant/RBAC context, repositories | API, tools, worker |
| FSM service | Pipeline transition config | Lead/Deal services |
| Audit service | Actor context, transaction session | Every mutating service |
| Automation engine | Domain events, Redis, worker | Delayed actions |
| Analytics service | Tenant-scoped repositories | Dashboard and AI read tool |
| Outbox dispatcher | DB outbox, Redis | Worker/integrations/notifications |

## Critical flows

### Normal tool execution

```mermaid
sequenceDiagram
    participant User
    participant AI
    participant Registry
    participant Policy
    participant Service
    participant DB
    User->>AI: Natural-language request
    AI->>Registry: typed tool call
    Registry->>Policy: actor + tenant + permission + risk
    alt clarification required
      Policy-->>AI: missing required inputs
      AI-->>User: clarification question
    else confirmation required
      Policy-->>AI: pending_action_id + preview
      AI-->>User: confirm/cancel
    else executable
      Policy->>Service: validated command
      Service->>DB: transaction + audit/outbox
      DB-->>Service: committed result
      Service-->>AI: typed result
      AI-->>User: evidence-based response
    end
```

### `move_lead`

В одной транзакции: resolve tenant → load lead/pipeline/stage under tenant → permission → autonomous/HITL policy → FSM → update lead → AuditLog → AIActivity reference → outbox events → commit. Любая ошибка откатывает все изменения.

### AI onboarding apply

Description analysis and preview are read-only. Confirmation binds a hash of the blueprint. Apply revalidates actor/tenant and creates pipeline, ordered stages, custom fields and automations in one transaction. Cancel/expiry creates no CRM objects.

## Transaction and consistency model

- PostgreSQL is the source of truth.
- One service command owns one transaction; nested services share the same unit of work.
- Audit row and business mutation commit atomically.
- External/async side effects use transactional outbox, not direct publish before commit.
- Worker executions have idempotency keys and an execution ledger.
- Bulk operations persist immutable selection criteria/snapshot metadata, then revalidate every entity at execution.
- Optimistic version (`version`) is recommended for mutable/high-contention records and PendingAction revalidation.

## API and event contracts

- REST JSON, Pydantic v2 schemas, generated OpenAPI.
- JWT authenticates user; active membership resolves organization server-side.
- Standard error envelope: `code`, `message`, `details`, `request_id`, `retryable`.
- SSE events: `thinking`, `tool_started`, `tool_progress`, `tool_completed`, `confirmation_required`, `error`, `completed`.
- Exactly one terminal event (`error` or `completed`) per execution stream.

## Runtime topology

Docker Compose services: PostgreSQL + pgvector, Redis, backend, frontend and worker. Production separates web/API and worker processes, uses persistent volumes, health/readiness checks, migrations as an explicit release step, reverse proxy/TLS at VPS edge, and environment-managed secrets.

## Frontend boundaries

Routes match the master prompt. Feature folders consume generated API types. Kanban drag invokes the same move service/HITL policy as AI, so UI and AI cannot diverge. Cmd+K and AI Sidebar share one conversation/execution API and reconnectable SSE stream.

## Observability

Every request carries `request_id`; AI flows add `conversation_id`, `execution_id`, `tool_execution_id`; mutations add `audit_id`. Structured logs and error hooks must exclude secrets and redact message content according to policy. Metrics cover request/tool latency, error rate, pending confirmation expiry, worker retries, FSM rejects and cross-tenant denials.

## Quality gates by phase

No phase advances until relevant lint/tests/typecheck/build pass and architecture drift is reviewed. Security-critical tests include forged tenant IDs, cross-tenant reads/writes, unauthorized tools/deletes/bulk actions, confirmation replay/bypass, expired actions and stale permission revalidation.

## Architecture decisions

| ADR | Decision | Rationale |
|---|---|---|
| ADR-001 | Membership-based tenancy | Supports current single-active-org UX and future multi-org users/custom roles |
| ADR-002 | Service-owned business logic | Same invariants for UI, AI and worker |
| ADR-003 | Allowlisted typed tools | Makes LLM capability bounded and auditable |
| ADR-004 | PostgreSQL transaction + outbox | Atomic state/audit with reliable async delivery |
| ADR-005 | Backend-owned HITL | Prevents client/prompt confirmation bypass |
| ADR-006 | Configurable FSM | Pipelines remain universal without hardcoded stages |

## PHASE 0 conclusion

Архитектура соответствует ТЗ при условии соблюдения двух обязательных уточнений: autonomous lead movement работает только по заранее подтверждённой scoped policy, а массовые сценарии реализуются отдельными BULK tools, а не циклом скрытых одиночных writes.
