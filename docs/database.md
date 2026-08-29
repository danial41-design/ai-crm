# Database and ERD

Статус: PHASE 0 logical model. Физические миграции не создавались.

## Modeling rules

- PostgreSQL, UUID primary keys, timezone-aware `created_at`/`updated_at`.
- Tenant-owned rows contain non-null `organization_id`; global identity/permission catalog rows are the only exceptions.
- Foreign keys between tenant-owned records are protected by service checks and, where practical, composite uniqueness/FK including `organization_id`.
- Soft delete is not assumed universally: destructive behavior is defined per entity and always audited/HITL-protected.
- Flexible business attributes use validated `custom_data JSONB`; system invariants stay in typed columns.
- Monetary values use `numeric`, never float; currency is explicit at organization/deal level.

## ERD

```mermaid
erDiagram
    USER ||--o{ ORGANIZATION_MEMBERSHIP : joins
    ORGANIZATION ||--o{ ORGANIZATION_MEMBERSHIP : has
    ORGANIZATION_MEMBERSHIP ||--o{ USER_ROLE : receives
    ROLE ||--o{ USER_ROLE : assigned
    ROLE ||--o{ ROLE_PERMISSION : grants
    PERMISSION ||--o{ ROLE_PERMISSION : included

    ORGANIZATION ||--o{ CONTACT : owns
    ORGANIZATION ||--o{ COMPANY : owns
    COMPANY ||--o{ CONTACT : employs
    CONTACT ||--o{ LEAD : referenced_by
    COMPANY ||--o{ LEAD : referenced_by
    ORGANIZATION_MEMBERSHIP ||--o{ LEAD : responsible_for

    ORGANIZATION ||--o{ PIPELINE : owns
    PIPELINE ||--o{ PIPELINE_STAGE : contains
    PIPELINE_STAGE ||--o{ PIPELINE_TRANSITION : source
    PIPELINE_STAGE ||--o{ PIPELINE_TRANSITION : target
    PIPELINE ||--o{ LEAD : organizes
    PIPELINE_STAGE ||--o{ LEAD : locates
    LEAD ||--o| DEAL : may_convert_to

    ORGANIZATION ||--o{ PRODUCT : owns
    ORGANIZATION ||--o{ SERVICE : owns
    DEAL ||--o{ DEAL_LINE_ITEM : contains
    PRODUCT ||--o{ DEAL_LINE_ITEM : product
    SERVICE ||--o{ DEAL_LINE_ITEM : service

    ORGANIZATION ||--o{ TASK : owns
    ORGANIZATION ||--o{ EVENT : owns
    ORGANIZATION ||--o{ ACTIVITY : owns
    ORGANIZATION ||--o{ MESSAGE : owns
    ORGANIZATION ||--o{ TEMPLATE : owns
    CONTACT ||--o{ MESSAGE : participates
    LEAD ||--o{ ACTIVITY : has

    ORGANIZATION ||--o{ CUSTOM_FIELD : defines
    ORGANIZATION ||--o{ AUTOMATION : defines
    AUTOMATION ||--o{ AUTOMATION_EXECUTION : runs
    ORGANIZATION ||--o{ NOTIFICATION : owns
    ORGANIZATION ||--o{ INTEGRATION : configures

    ORGANIZATION ||--o{ AI_CONVERSATION : owns
    AI_CONVERSATION ||--o{ AI_ACTIVITY : records
    AI_ACTIVITY ||--o{ TOOL_EXECUTION : invokes
    ORGANIZATION ||--o{ PENDING_ACTION : owns
    PENDING_ACTION ||--o{ TOOL_EXECUTION : authorizes
    ORGANIZATION ||--o{ AUTONOMY_POLICY : permits

    ORGANIZATION ||--o{ AUDIT_LOG : records
    ORGANIZATION ||--o{ OUTBOX_EVENT : emits
```

## Identity, tenancy and RBAC

| Table | Essential fields and constraints |
|---|---|
| `users` | `id`, normalized unique `email`, password hash/auth provider fields, status, timestamps; not tenant-owned |
| `organizations` | `id`, `name`, `country`, `city`, `timezone`, `currency`, `business_type`, settings JSONB, timestamps |
| `organization_memberships` | `id`, `organization_id`, `user_id`, status, owner flag, timestamps; unique `(organization_id,user_id)` |
| `roles` | `id`, nullable `organization_id` (`NULL` for system role templates), `key`, `name`, timestamps; unique in scope |
| `permissions` | stable global `key`, description; immutable application catalog |
| `role_permissions` | `role_id`, `permission_id`; unique pair |
| `user_roles` | `membership_id`, `role_id`; role organization must match membership organization or be system template |

## CRM core catalog

| Table | Essential fields |
|---|---|
| `contacts` | organization, names, communication fields, company FK, owner/responsible membership, status, `custom_data` |
| `companies` | organization, name, identifiers/contact fields, responsible membership, `custom_data` |
| `leads` | organization, contact/company, pipeline/stage, responsible membership, source, status, estimated value/currency, `custom_data`, version |
| `deals` | organization, lead/contact/company, pipeline/stage if deal pipeline is enabled, responsible, status, amount/currency, won/lost timestamps, `custom_data`, version |
| `pipelines` | organization, name, description, entity type (`lead`/`deal`), settings JSONB, timestamps |
| `pipeline_stages` | organization, pipeline, name, `position`, probability, type, settings; unique `(pipeline_id,position)` and `(pipeline_id,name)` |
| `pipeline_transitions` | organization, pipeline, source stage, target stage, enabled, conditions JSONB; unique source/target pair |
| `products` / `services` | organization, name, description, active, price/currency, `custom_data` |
| `deal_line_items` | organization, deal, exactly one product/service reference, quantity, unit price, discount, total snapshot |
| `tasks` | organization, title, description, status, priority, due_at, assignee membership, polymorphic subject (`entity_type`,`entity_id`) |
| `events` | organization, title, starts/ends, timezone, location/conferencing, organizer, polymorphic subject, status |
| `activities` | organization, actor, type, subject, structured payload, occurred_at; immutable timeline record |
| `messages` | organization, channel, direction, participants, contact/lead/deal refs, body or secured content ref, external ID, sent/received time |
| `templates` | organization, type/channel, name, content, variables schema JSONB, version, active |
| `notifications` | organization, recipient membership, type, payload, read_at, timestamps |
| `integrations` | organization, provider, status, encrypted credential reference, config JSONB, last_sync/error metadata |

Polymorphic references are always validated by tenant-aware services; repositories never accept an unchecked `entity_id`.

## Configuration metadata

### `custom_fields`

Fields: `id`, `organization_id`, `entity_type`, `key`, `name`, `field_type`, `required`, `config JSONB`, active, timestamps. Constraints: unique `(organization_id, entity_type, key)`; reserved system keys rejected. All writes to an entity validate `custom_data` against active metadata, including type, required value, enum/range and relation constraints.

### Future custom objects

The extension point reserves `custom_object_definitions`, `custom_object_fields` and `custom_records` with JSONB values. This is **Deferred**, not part of current implementation claims. It must reuse tenant, RBAC, audit, search and tool policies rather than introduce per-industry tables.

## Automation model

| Table | Purpose |
|---|---|
| `automations` | name, status, trigger type/config, condition tree, delay config, action list, version |
| `automation_executions` | automation/version, triggering event, state, scheduled/started/finished timestamps, idempotency key, result/error |
| `outbox_events` | event type, aggregate reference, payload, state, attempts, available_at; written in business transaction |

Delayed work is queued from committed outbox events. A unique idempotency key prevents duplicate action effects after retries.

## AI, HITL and audit model

| Table | Essential fields |
|---|---|
| `ai_conversations` | organization, user, status, context summary/reference, timestamps |
| `ai_activities` | organization, user, conversation, user request, intent, plan JSONB, tool calls/results JSONB, changes JSONB, result, error, timestamp |
| `tool_executions` | organization, AI activity, tool key/version, input hash/redacted input, status, timing, result/error, pending action, idempotency key |
| `pending_actions` | organization, actor user/membership, tool key/version, normalized command, description, affected count/entities/snapshot, risk, state, payload hash, expires_at, confirmed/cancelled metadata, version |
| `autonomy_policies` | organization, scope, allowed tools/entities/transitions, limits, effective/expiry time, grantor, state, version |
| `audit_logs` | organization, user, source USER/AI/SYSTEM, action/tool, entity type/id, old/new JSONB, reason, request/execution IDs, timestamp; append-only |

PendingAction stores a server-normalized command and hash, not credentials or raw secrets. Confirmation is one-time, actor-bound, tenant-bound, expiry-bound and versioned.

## Key constraints and indexes

- Tenant-first B-tree indexes: `(organization_id, id)`, plus organization + common filter/order columns.
- Leads: `(organization_id,pipeline_id,stage_id)`, responsible/status, created_at, source; GIN on `custom_data` only for demonstrated query needs.
- Tasks: organization + assignee/status/due_at.
- Messages: unique provider/external ID within organization; contact/lead and occurred time indexes.
- Audit/AI activity: organization + timestamp, entity reference, conversation/execution reference; retention/partitioning can be introduced by volume.
- Pipeline stages: unique ordered position; target stage/pipeline tenant consistency is mandatory.
- Partial indexes for active automations, unread notifications and pending/unexpired actions.
- pgvector index is introduced only when semantic retrieval is enabled and an embedding model/dimension is fixed by migration.

## Delete and retention behavior

Deletion semantics must be explicit per aggregate. Configuration/entities referenced by history normally become inactive/archived; irreversible purge is a separate privileged retention process. Audit logs are append-only and never cascaded by ordinary entity deletion. AI message content, integration secrets and personal data require documented retention/redaction rules before production.

## Transaction boundaries

- `move_lead`: lead update + activity + audit + outbox + AI references.
- AI onboarding apply: complete blueprint application or rollback.
- Automation action: execution state + mutation + audit + next outbox event.
- Bulk action: one command record; chunk transactions permitted, with per-chunk ledger and final partial-failure report. Destructive all-or-nothing operations require an explicit size limit.

## ERD validation checklist

- Every tenant-owned aggregate has organization scope.
- Actor assignment uses organization membership, not an unchecked global user ID.
- Pipeline and stage consistency can be validated without LLM input.
- Flexible data is metadata-validated; JSONB is not an escape from schema.
- Audit, AI activity and tool execution are separate but correlated.
- Async side effects cannot be published before the state transaction commits.
