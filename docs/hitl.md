# HITL Matrix and Pending Action Protocol

Статус: PHASE 0 policy specification.

## Risk classes

| Risk | Definition | Default confirmation |
|---|---|---|
| READ | Search, view, analytics, reports; no CRM mutation | No |
| WRITE | Create/update/configuration change | Yes |
| DESTRUCTIVE | Delete, irreversible data loss or employee/pipeline removal | Always |
| BULK | Multi-entity update/move/send, regardless of per-item safety | Always |

Risk is assigned in the server registry and can only be made stricter at runtime. The LLM or frontend cannot downgrade it.

## HITL matrix

| Operation | Risk | Confirmation | Preview must show | Revalidation |
|---|---|---|---|---|
| Search/view entity | READ | No | Filters and result count where useful | Tenant + read permission |
| Analytics/report | READ | No | Period, metric definitions, filters | Tenant + analytics permission |
| Create contact/company/lead/deal | WRITE | Yes | Entity summary, relations, duplicates/warnings | Tenant, create permission, references, schema |
| Create task/event | WRITE | Yes | Title, assignee/attendees, date/timezone, subject | Membership, calendar/task permissions, version |
| Create pipeline/stage | WRITE | Yes | Name, order, entity type, duplicates | Tenant, permission, uniqueness |
| Update CRM record | WRITE | Yes | Field-level before → after diff | Tenant, permission, expected version |
| Change stage/pipeline/FSM config | WRITE | Yes | Affected flows/entities and transition impact | Tenant, permission, invariants/version |
| Create/update automation | WRITE | Yes | Trigger/conditions/delay/actions, integration needs | Permission, integrations, limits, version |
| Create/update Custom Field | WRITE | Yes | Entity/key/type/required/config and migration impact | Permission, key/type compatibility |
| Move one lead/deal manually through AI | WRITE | Yes | Old → target stage/pipeline and reason | Tenant, permission, object versions, FSM |
| Autonomous single lead/deal move inside approved policy | WRITE | No per action | Recorded policy/evidence in activity history | Tenant, permission, policy scope/expiry, confidence, FSM |
| Delete normal CRM entity | DESTRUCTIVE | Always | Identity, references, archive/purge behavior | All checks + current dependency count |
| Delete employee | DESTRUCTIVE | Always | Employee, assigned records, reassignment plan | Role, last-Owner safeguard, current assignments |
| Delete stage/pipeline | DESTRUCTIVE | Always | Leads/deals/stages/transitions affected, migration plan | Permissions, current counts, target validity |
| Delete Custom Field | DESTRUCTIVE | Always | Records containing data and retention/export choice | Permission, fresh affected count/version |
| Bulk move/update leads | BULK | Always | Frozen criteria, count, sample, target/diff, rejects | Permission for all, set/count delta, FSM per record |
| Mass mailing | BULK | Always | Recipient count/sample, template, channel, opt-outs, rate/cost warning | Permission, integration, consent/opt-out, fresh set |
| AI onboarding preview | READ | No | Complete blueprint and warnings | Organization read/config eligibility |
| AI onboarding apply | WRITE/BULK | Always | Object counts and exact blueprint version/hash | Tenant, permission, schema/integration, duplicates |
| Enable/change autonomy policy | WRITE/high impact | Always | Scope, transitions/tools, max batch, confidence, expiry | Owner/Admin grant permission and policy limits |

## Resolution of the autonomy/confirmation tension

The TЗ requires both confirmation for writes and automatic lead management. The safe interpretation is two-level consent:

1. Enabling an `AutonomyPolicy` is an explicitly confirmed high-impact WRITE.
2. Subsequent moves need no per-action prompt only when they remain inside the exact approved scope.
3. Any policy miss, ambiguity, low confidence, destructive/bulk effect, expired grant or permission/FSM change returns to HITL.

Autonomy never covers deletion, mass mailing, general bulk updates, employee/role changes, pipeline deletion or integration credential changes.

## PendingAction state machine

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> CONFIRMED: valid actor confirmation
    PENDING --> CANCELLED: actor cancels
    PENDING --> EXPIRED: expires_at reached
    PENDING --> INVALIDATED: permission/data/policy changed
    CONFIRMED --> EXECUTING: atomic claim
    EXECUTING --> SUCCEEDED
    EXECUTING --> FAILED
    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    EXPIRED --> [*]
    INVALIDATED --> [*]
```

Only one transition from CONFIRMED to EXECUTING is permitted. Confirmation is not execution success.

## PendingAction payload

Required fields: `id`, organization, actor membership/user, conversation/execution, tool key/version, normalized command (server-only), payload hash, action/description, affected count/entities or frozen criteria, risk level, preview/warnings, state/version, created/expires timestamps and confirmation/cancellation metadata.

The user receives only safe preview data. Secret values, internal policy details and unrestricted command payloads are not echoed.

## Confirmation protocol

1. Tool request passes schema validation and safe preview planning without mutation.
2. Backend stores normalized command and hash; emits `confirmation_required`.
3. Frontend submits only PendingAction ID plus expected pending version and confirm/cancel decision.
4. Backend authenticates the same actor and active tenant membership.
5. Backend atomically claims the pending action and revalidates permission, tenant, object versions, dependencies, affected set/count, FSM, integration and policy.
6. Material drift invalidates the action and returns a new preview; it never silently applies changed scope.
7. Service executes; AuditLog and AIActivity/tool execution record the decision and result.

## Bulk safeguards

- Always use dedicated BULK tools; never hide bulk behavior as an AI loop of single writes.
- Store canonical filters and a selection fingerprint. For bounded sets, store entity IDs/versions; for large sets, re-query and compare count/hash/sample.
- Define hard tenant/tool limits and chunking policy.
- Preview expected successes, exclusions and FSM/permission rejects.
- If actual scope materially differs at execution, invalidate and request fresh confirmation.
- Report partial failures honestly with processed/succeeded/failed counts and recovery path.

## Expiry, cancellation and replay

Default expiry is a configuration value with shorter windows for destructive/bulk actions. Cancel/expiry leaves CRM state unchanged. PendingAction is actor-, tenant-, tool-version- and payload-bound; it cannot be transferred, edited, reused or replayed. A completed action queried again returns its terminal result without re-execution.

## UX requirements

The confirmation panel displays action, human-readable diff/target, affected count/sample, risk label, warnings, expiry and `[Подтвердить] [Отмена]`. The UI distinguishes “awaiting confirmation”, “executing”, “completed” and “failed”; pressing confirm never immediately renders “done” before the backend terminal result.

## Required tests

- WRITE/DESTRUCTIVE/BULK cannot execute without required confirmation.
- READ never creates an unnecessary PendingAction.
- Another user/tenant cannot view or confirm an action.
- Modified payload, replay, double-click and expired confirmation fail safely.
- Revoked role/membership and stale entity/FSM invalidate execution.
- Bulk set drift creates a new preview.
- Cancelled/expired onboarding creates zero CRM objects.
- Autonomous move succeeds only inside active bounded policy; out-of-scope and low-confidence moves require HITL.
