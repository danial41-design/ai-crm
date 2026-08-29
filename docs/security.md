# Security and RBAC Matrix

Статус: PHASE 0 policy baseline.

## Trust boundaries

Untrusted inputs include frontend payloads, LLM tool arguments, integration webhooks and Redis jobs. Trusted identity/tenant data is created only by backend authentication and membership resolution. UI checks and prompts improve UX but are never authorization controls.

## Authentication and tenant context

- JWT validation checks signature, issuer/audience, expiry and user status.
- Active Organization is resolved through an active membership. Client `organization_id` is ignored/rejected as authority.
- Sensitive token/session lifecycle, password hashing, refresh/revocation and rate limits must be finalized in PHASE 3 threat modeling.
- Tools execute as current user; workers execute as a restricted system principal with original actor/organization metadata and service-specific permission.

## RBAC model

Permissions are stable action keys. Roles aggregate permissions; memberships receive roles. System roles provide defaults, while organization-scoped Custom Roles can override the Employee baseline without editing code.

Legend: **A** all organization records; **S** assigned/owned records and explicitly shared scope; **—** denied. Owner safeguards cannot be delegated (for example, removing the last Owner).

| Capability | Permission keys | Owner | Admin | Manager | Employee |
|---|---|---:|---:|---:|---:|
| Organization view | `organization.read` | A | A | A | A |
| Organization settings | `organization.update` | A | A | — | — |
| Billing/delete organization | `organization.billing`, `organization.delete` | A | — | — | — |
| Employees view | `users.read` | A | A | A | S |
| Invite/update employees | `users.invite`, `users.update` | A | A | — | — |
| Remove employees | `users.remove` | A | A* | — | — |
| Roles/permissions manage | `roles.manage` | A | A* | — | — |
| Contacts read/create/update | `contacts.read/create/update` | A | A | A | S |
| Contacts delete | `contacts.delete` | A | A | A* | — |
| Companies read/create/update | `companies.read/create/update` | A | A | A | S |
| Companies delete | `companies.delete` | A | A | A* | — |
| Leads read/create/update/move | `leads.read/create/update/move` | A | A | A | S |
| Leads delete | `leads.delete` | A | A | A* | — |
| Leads bulk operations | `leads.bulk_move/bulk_update` | A | A | A* | — |
| Deals read/create/update/move | `deals.read/create/update/move` | A | A | A | S |
| Deals delete | `deals.delete` | A | A | A* | — |
| Pipelines view | `pipelines.read` | A | A | A | A |
| Pipelines/stages create/update | `pipelines.create/update` | A | A | A* | — |
| Pipelines/stages delete | `pipelines.delete/delete_stage` | A | A | — | — |
| Products/services read | `products.read`, `services.read` | A | A | A | A |
| Products/services manage | `products.*`, `services.create/update/delete` | A | A | A* | — |
| Tasks read/create/update | `tasks.read/create/update` | A | A | A | S |
| Tasks delete | `tasks.delete` | A | A | A | S |
| Calendar read/create/update | `calendar.read/create/update` | A | A | A | S |
| Calendar delete | `calendar.delete` | A | A | A | S |
| Messages read/send | `messages.read/send` | A | A | A | S |
| Mass messaging | `messages.bulk_send` | A | A | A* | — |
| Templates manage | `templates.create/update/delete` | A | A | A | S* |
| Automations read | `automations.read` | A | A | A | S* |
| Automations create/update | `automations.create/update` | A | A | A* | — |
| Automations delete | `automations.delete` | A | A | — | — |
| Custom fields read | `custom_fields.read` | A | A | A | A |
| Custom fields create/update | `custom_fields.create/update` | A | A | A* | — |
| Custom fields delete | `custom_fields.delete` | A | A | — | — |
| Analytics | `analytics.read` | A | A | A | S |
| Audit view/export | `audit.read/export` | A | A | A* | — |
| Integrations manage | `integrations.read/create/update/delete` | A | A | — | — |
| AI use | `ai.use` | A | A | A | S |
| AI autonomy policy grant | `ai.autonomy.manage` | A | A* | — | — |
| AI activity view | `ai_activity.read` | A | A | A* | S (own) |

`*` means bounded by separate policy/HITL: Admin cannot remove/demote the last Owner; Manager destructive/bulk/config rights are optional defaults and may be disabled; Employee template/automation visibility is limited; AI autonomy grants are narrow and always confirmed.

## Authorization algorithm

1. Authenticate user and validate active status.
2. Resolve active organization membership server-side.
3. Resolve permission grant and record scope (A/S).
4. Load target through tenant-scoped repository; do not load globally then compare.
5. Apply domain policy (ownership/assignment/FSM/integration).
6. Apply HITL/autonomy policy.
7. Execute service transaction and audit.

All steps fail closed. The same algorithm applies to REST, AI tools and worker actions.

## Security controls by threat

| Threat | Required control | Verification |
|---|---|---|
| Forged organization ID | Ignore/reject payload tenant; auth-derived context | Cross-tenant API/tool tests |
| IDOR/object enumeration | Tenant-scoped lookup and non-enumerating errors | Random UUID tenant tests |
| Prompt/tool injection | Static registry, strict schemas, no arbitrary tool/URL/SQL | Adversarial agent evals |
| Confirmation bypass/replay | Actor/tenant/payload hash/expiry/single-use/version binding | HITL replay and stale tests |
| Privilege escalation | Central permissions + role-scope invariants | Unauthorized role/tool tests |
| Worker privilege confusion | Restricted system principal + original context + policy recheck | Forged job tests |
| Secret leakage | Secret manager/env, encrypted integration refs, log/prompt redaction | Secret scanning/log tests |
| Mass accidental damage | BULK tool, preview, count/snapshot, hard limits, HITL | Bulk approval/E2E tests |
| Race/TOCTOU | Expected versions and confirmation-time revalidation | Concurrent change tests |
| Audit tampering | Append-only permissions and atomic audit writes | DB permission/integration tests |

## Data handling

Use TLS in transit and encrypted storage/credential references at rest. Passwords use a modern adaptive hash. Integration secrets are never returned through GET/tools. Logs default to metadata and IDs, with content redaction and retention. Backups are encrypted and restore-tested. Production data retention, data subject deletion and residency are deployment decisions that must be documented before launch.

## Required security tests

- Org A cannot read/update/delete/move any Org B entity through API, tool or worker.
- Frontend/LLM `organization_id` cannot override actor tenant.
- Missing permission blocks tool before service mutation.
- Employee scope cannot be widened through filters or polymorphic entity IDs.
- Delete/bulk/WRITE confirmation cannot be skipped, replayed, modified or confirmed by another actor.
- Permission/membership revoked after preview blocks confirmation execution.
- Stage/pipeline tenant mismatch and invalid FSM transition are rejected.
- Last Owner cannot be removed/demoted.
- AI cannot invoke unregistered tools or inject raw query/HTTP/SQL/execution instructions.

## Security sign-off gate

Before production, PHASE 3 must finalize token lifecycle, password policy, CORS/CSRF stance, rate limits, content retention, encryption/key management and deployment network boundaries. This PHASE 0 matrix defines authorization semantics but does not claim operational certification.
