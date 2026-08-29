# AI Tool Registry Specification

Статус: PHASE 0 contract + реализованный server-side Registry v1. Операции сообщений,
требующие внешнего провайдера, fail closed до настройки интеграции; SSE пока сообщает
только жизненный цикл принятого execution.

## Registry invariant

AI вызывает только зарегистрированную версию tool. Adapter не содержит SQL и обращается к domain service с серверными `ActorContext` и `TenantContext`. Поля actor/organization никогда не принимаются из LLM arguments.

## Tool descriptor

Каждая запись Registry обязана содержать:

| Field | Meaning |
|---|---|
| `key`, `version`, `description` | Stable identity and model-facing purpose |
| `input_model`, `output_model` | Pydantic v2 schemas; unknown fields rejected |
| `required_permissions` | Central permission keys, checked server-side |
| `risk_level` | READ, WRITE, DESTRUCTIVE or BULK |
| `confirmation_policy` | NEVER, REQUIRED or POLICY_BOUND |
| `tenant_scope` | How service derives and applies current organization |
| `audit_policy` | Audit action/entity/reason requirements and redaction |
| `idempotency_policy` | Required for create, retryable write and bulk execution |
| `timeout/retry_policy` | Retry only safe/transient failures; no blind mutation retry |
| `service_handler` | Explicit application service method |

## Common execution envelope

Input is `{arguments, idempotency_key?, expected_version?}` plus server-only execution context. Output is `{status, data, affected_count, affected_entities, warnings, audit_ids, execution_id}`. Policy outcomes can return `{status: confirmation_required, pending_action_id, preview, expires_at}` without applying the command.

Errors use stable codes: `VALIDATION_ERROR`, `NOT_FOUND`, `PERMISSION_DENIED`, `CONFIRMATION_REQUIRED`, `CONFIRMATION_EXPIRED`, `CONFLICT`, `FSM_TRANSITION_DENIED`, `INTEGRATION_UNAVAILABLE`, `DEPENDENCY_ERROR`, `RATE_LIMITED`, `INTERNAL_ERROR`. Cross-tenant object lookup uses a non-enumerating not-found/denied policy.

## Registry matrix

Legend: confirmation **No** = no HITL; **Yes** = always/normal WRITE confirmation; **Policy** = confirmation unless covered by a valid previously approved bounded autonomy policy.

### READ

| Tool | Permission | Risk | Confirmation | Service result |
|---|---|---|---|---|
| `search_contacts` | `contacts.read` | READ | No | Paginated tenant contacts + match metadata |
| `get_contact` | `contacts.read` | READ | No | One authorized contact |
| `search_companies` | `companies.read` | READ | No | Paginated companies |
| `search_leads` | `leads.read` | READ | No | Leads with explicit filters/pagination |
| `get_lead` | `leads.read` | READ | No | Lead plus permitted relations |
| `search_deals` | `deals.read` | READ | No | Paginated deals |
| `get_deal` | `deals.read` | READ | No | Deal plus permitted relations |
| `get_pipelines` | `pipelines.read` | READ | No | Pipelines and optional stage summaries |
| `get_pipeline` | `pipelines.read` | READ | No | Pipeline with ordered stages/transitions |
| `get_services` | `services.read` | READ | No | Active/all services |
| `get_employees` | `users.read` | READ | No | Organization memberships visible to actor |
| `get_tasks` | `tasks.read` | READ | No | Authorized tasks by filters |
| `get_calendar` | `calendar.read` | READ | No | Events for explicit time range |
| `get_analytics` | `analytics.read` | READ | No | Defined metrics, period, dimensions, freshness |
| `get_automations` | `automations.read` | READ | No | Automation definitions/status, no secrets |
| `get_messages` | `messages.read` | READ | No | Authorized message metadata/content per policy |

All search tools require bounded `limit`, stable cursor, structured filters and explicit sort. They never accept raw SQL/filter expressions.

### CREATE

| Tool | Permission | Risk | Confirmation | Mandatory validation |
|---|---|---|---|---|
| `create_contact` | `contacts.create` | WRITE | Yes | Identity/contact schema, duplicates warning |
| `create_company` | `companies.create` | WRITE | Yes | Name and normalized identifiers |
| `create_lead` | `leads.create` | WRITE | Yes | Tenant contact/company/pipeline/stage; custom fields |
| `create_deal` | `deals.create` | WRITE | Yes | Relations, amount/currency, stage |
| `create_service` | `services.create` | WRITE | Yes | Name, price/currency, duplicate policy |
| `create_task` | `tasks.create` | WRITE | Yes | Assignee membership, due timezone, subject access |
| `create_event` | `calendar.create` | WRITE | Yes | Time range/timezone, attendees, subject access |
| `create_pipeline` | `pipelines.create` | WRITE | Yes | Unique scoped name/entity type |
| `create_stage` | `pipelines.update` | WRITE | Yes | Pipeline tenant, position/name uniqueness |
| `create_automation` | `automations.create` | WRITE | Yes | Trigger/conditions/actions, integrations, limits |
| `create_template` | `templates.create` | WRITE | Yes | Type/channel/variable schema |
| `create_custom_field` | `custom_fields.create` | WRITE | Yes | Entity type, safe key, type/config consistency |
| `create_employee`* | `users.invite` | WRITE | Yes | Email, role(s), invitation policy |

### UPDATE and MOVE

| Tool | Permission | Risk | Confirmation | Mandatory validation |
|---|---|---|---|---|
| `update_contact` | `contacts.update` | WRITE | Yes | Field allowlist, expected version, custom schema |
| `update_company` | `companies.update` | WRITE | Yes | Field allowlist/version |
| `update_lead` | `leads.update` | WRITE | Yes | Non-transition fields; stage changes use `move_lead` |
| `update_deal` | `deals.update` | WRITE | Yes | Non-transition fields; stage changes use `move_deal` |
| `update_service` | `services.update` | WRITE | Yes | Field allowlist/version |
| `update_task` | `tasks.update` | WRITE | Yes | Assignment/subject permissions/version |
| `update_event` | `calendar.update` | WRITE | Yes | Time/attendee permissions/version |
| `update_pipeline` | `pipelines.update` | WRITE | Yes | Safe config/name changes/version |
| `update_stage` | `pipelines.update` | WRITE | Yes | Position/type/probability/FSM impact preview |
| `update_employee` | `users.update` | WRITE | Yes | Membership/role scope; cannot demote last Owner |
| `update_automation` | `automations.update` | WRITE | Yes | Versioned definition/integration validation |
| `update_custom_field` | `custom_fields.update` | WRITE | Yes | Compatibility/migration impact preview |
| `move_lead` | `leads.move` | WRITE | Policy | 10 checks, FSM, reason, atomic logs |
| `move_deal` | `deals.move` | WRITE | Policy | Tenant/RBAC/FSM/reason, atomic logs |

`move_lead` input: `lead_id`, `target_pipeline_id`, `target_stage_id`, `reason`, optional `expected_version`. The service verifies lead, pipeline and stage existence and tenant ownership, stage/pipeline relation, actor permission, AI autonomy/HITL authorization and FSM transition.

### DELETE

| Tool | Permission | Risk | Confirmation | Notes |
|---|---|---|---|---|
| `delete_contact` | `contacts.delete` | DESTRUCTIVE | Yes | Referential impact preview |
| `delete_company` | `companies.delete` | DESTRUCTIVE | Yes | Referential impact preview |
| `delete_lead` | `leads.delete` | DESTRUCTIVE | Yes | Audit/history retention |
| `delete_deal` | `deals.delete` | DESTRUCTIVE | Yes | Financial/history retention |
| `delete_service` | `services.delete` | DESTRUCTIVE | Yes | Prefer deactivate when referenced |
| `delete_task` | `tasks.delete` | DESTRUCTIVE | Yes | Actor/assignee policy |
| `delete_stage` | `pipelines.delete_stage` | DESTRUCTIVE | Yes | Must preview/migrate leads and FSM edges |
| `delete_automation` | `automations.delete` | DESTRUCTIVE | Yes | Cancel future runs safely |
| `delete_custom_field` | `custom_fields.delete` | DESTRUCTIVE | Yes | Data-loss preview/retention mode |
| `delete_employee`* | `users.remove` | DESTRUCTIVE | Yes | Reassignment and last-Owner safeguards |
| `delete_pipeline`* | `pipelines.delete` | DESTRUCTIVE | Yes | Leads/deals/stages impact and migration plan |

### BULK

| Tool | Permission | Risk | Confirmation | Required preview |
|---|---|---|---|---|
| `bulk_move_leads`* | `leads.bulk_move` | BULK | Yes | Frozen filters/snapshot, count, sample, target, FSM rejects |
| `bulk_update_leads`* | `leads.bulk_update` | BULK | Yes | Changed fields, count, sample, conflicts |
| `bulk_send_messages`* | `messages.bulk_send` | BULK | Yes | Recipients, template/channel, integration, opt-out/rate limits |

Items marked `*` close explicit requirement gaps: the TЗ contains employee creation/deletion, pipeline deletion and bulk lead/mailing scenarios, while the literal registry list omits corresponding tools. They are required additions, not implementation claims. Generic `bulk_update_entities` is intentionally rejected: entity-specific tools make permissions, previews and invariants auditable.

## `move_lead` result contract

Success returns lead ID/version, old/new pipeline and stage, reason, triggered automation/outbox references, audit ID and AIActivity/tool execution IDs. A denied transition returns `FSM_TRANSITION_DENIED` with safe allowed-target metadata if actor may view it. No partial update or success wording is allowed.

## HITL integration

For a confirmation-required call, Registry validates the command enough to produce a truthful preview, then stores a normalized payload/hash in PendingAction. Confirmation never submits replacement arguments; it references the PendingAction. Execution rechecks actor, active membership, permissions, tenant, object versions, affected set, autonomy rules and expiry.

## Audit and idempotency

- READ: AIActivity/tool execution; access logging according to data sensitivity. No mutation AuditLog.
- WRITE/DESTRUCTIVE/BULK: business change and AuditLog in the same transaction.
- Create and retryable actions require caller-generated idempotency keys scoped to tenant/tool/actor.
- Reusing a key with different arguments is a conflict.
- Tool output is recorded with redaction and size limits; secrets/message bodies are not duplicated into logs.

## Registry governance

Registry startup validation fails on duplicate key/version, missing permission, unsafe risk/confirmation pair, absent schemas or unbound handler. Tool schema changes require a new version and compatibility/eval coverage. Disabled tools are unavailable to planning and fail closed at execution.
