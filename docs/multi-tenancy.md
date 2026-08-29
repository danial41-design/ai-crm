# Multi-Tenancy

Статус: PHASE 0 security architecture.

## Isolation model

Shared PostgreSQL schema with row-level organization ownership. Every tenant-owned table has non-null `organization_id`. The active tenant comes from authenticated user membership and is propagated as an immutable backend `TenantContext`.

```mermaid
flowchart LR
    JWT --> User[Authenticated user]
    User --> Membership[Active organization membership]
    Membership --> TenantContext[Server TenantContext]
    TenantContext --> Permission[RBAC scope]
    TenantContext --> Repo[Tenant-scoped repository]
    Repo --> Query[organization_id predicate]
```

Frontend/LLM values may select a requested active membership ID, but backend proves that membership belongs to the user. An arbitrary `organization_id` never becomes authority.

## Enforcement layers

| Layer | Enforcement |
|---|---|
| Authentication | Valid user and active membership |
| API/tool dependency | Creates immutable actor/tenant context |
| Permission service | Role plus record scope within the tenant |
| Repository | Tenant predicate is mandatory by construction |
| Domain service | Cross-entity relations share organization; polymorphic refs validated |
| Database | Non-null tenant keys, composite constraints/FKs where practical |
| Async worker | Original tenant/actor context plus restricted system principal and revalidation |
| Audit | Every mutation stores organization and actor/source correlation |

PostgreSQL Row-Level Security may be added as defense in depth after connection/session strategy is proven, but it does not replace service/repository controls.

## Repository rules

- No unscoped `get(id)` for tenant-owned entities; signatures require TenantContext.
- Search/pagination/count/analytics all include tenant scope before user filters.
- Relation loaders and aggregates are tenant-scoped.
- Cross-tenant references are rejected even if UUIDs exist.
- Not-found responses do not reveal whether an object exists in another tenant.
- Background jobs carry IDs only as hints and reload records under tenant context.

## Membership model

`User` is a global identity; `OrganizationMembership` owns organization-specific status and role assignments. MVP can expose one active organization at a time. Owner is a protected membership invariant: every active organization must retain at least one active Owner.

## AI-specific isolation

- Conversation, AIActivity, PendingAction, tool execution and vector documents are tenant-owned.
- Context retrieval filters tenant and permission before any content reaches the model.
- The model cannot pass or override actor/tenant metadata.
- Tool outputs contain only authorized fields; relation expansion repeats access checks.
- Confirmation and autonomy policies are tenant- and actor-bound.

## Analytics and cache isolation

Cache keys include environment, organization, permission/scope fingerprint, query version and normalized filters. Shared cached aggregates without tenant namespace are forbidden. Analytics comparisons never combine tenants unless a separate platform-admin aggregate path is explicitly designed outside CRM user APIs.

## Integration and worker isolation

Integration credentials are stored/referenced per organization. Webhooks resolve provider account to tenant using server-held mapping, never payload organization IDs. Queue messages include tenant, actor/service principal, idempotency and event IDs; worker reloads and reauthorizes before mutation.

## Required tests

For representative direct, related, polymorphic, aggregate, cache, tool, PendingAction and worker paths:

- Org A cannot read/search/count/export Org B.
- Org A cannot update/delete/move Org B records.
- Org A stage cannot be assigned to Org B lead/pipeline.
- Forged payload/query/header/LLM organization IDs fail.
- AI retrieval and vector similarity cannot leak Org B content.
- Worker/webhook cannot act under a forged tenant.
- Cache does not return another tenant/scope result.
- Disabled membership immediately blocks API, tool confirmation and worker revalidation.

## Operational review

Migration scripts, admin jobs, backups and support tooling are privileged cross-tenant surfaces and need separate service roles, explicit runbooks and audit. Normal application DB credentials must not expose a cross-tenant admin API to users or the LLM.
