# AI Architecture

Статус: PHASE 0 specification. AI framework choice remains pluggable.

## Principle

The LLM interprets and plans; deterministic backend code authorizes and acts. The AI never receives database credentials, SQL, arbitrary execution, filesystem access or unrestricted network access.

```mermaid
flowchart TD
    Prompt --> Context[Conversation + tenant-safe retrieval]
    Context --> Intent[Intent and entities]
    Intent --> Plan[Typed execution plan]
    Plan --> Validate{Required data present?}
    Validate -- No --> Clarify[Persist pending task and ask]
    Validate -- Yes --> Registry[Allowlisted Tool Registry]
    Registry --> Policy[RBAC + tenant + HITL/autonomy]
    Policy --> Services[Domain services]
    Services --> Result[Typed evidence/result]
    Result --> Response[Truthful user response]
    Services --> Activity[AIActivity + Audit correlation]
```

## Components

| Component | Contract |
|---|---|
| Conversation service | Owns messages, active organization, actor, summaries and pending task links |
| Context resolver | Resolves explicit/current entities using tenant-scoped tools; Redis holds short-term state; optional pgvector only for authorized tenant data |
| Intent detector | Produces typed intent and confidence; low confidence triggers clarification, not mutation |
| Planner | Produces ordered tool steps, dependencies, expected effects and compensation/transaction strategy |
| Tool executor | Validates schema and registry version, applies policy gates, records execution and calls service adapter |
| HITL coordinator | Creates preview/pending action and resumes only after valid backend confirmation |
| Response composer | Describes committed results and failures from tool output; never invents completion |
| SSE publisher | Emits durable execution state events with correlation IDs |

## Execution state machine

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> CLARIFICATION_REQUIRED
    CLARIFICATION_REQUIRED --> RECEIVED: user supplies data
    RECEIVED --> PLANNED
    PLANNED --> CONFIRMATION_REQUIRED: policy requires HITL
    CONFIRMATION_REQUIRED --> CANCELLED
    CONFIRMATION_REQUIRED --> EXPIRED
    CONFIRMATION_REQUIRED --> EXECUTING: valid confirmation
    PLANNED --> EXECUTING: READ or valid autonomy policy
    EXECUTING --> COMPLETED
    EXECUTING --> FAILED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    EXPIRED --> [*]
```

## Clarification contract

Before any call, required fields and unambiguous entity references must be present. A missing email/role/date/timezone/target stage is not guessed. The pending task stores typed known fields, missing fields, original intent and expiry. On resume, context and permissions are re-resolved; user text cannot overwrite tenant/actor fields.

## Multi-step plans

A plan contains `step_id`, registered tool/version, arguments with references to prior outputs, preconditions, risk, atomic group and failure policy. Critical configuration flows execute in one service transaction. External/mixed flows use saga-style compensation only where a safe inverse exists; otherwise stop, report committed steps and supply a recovery action. The AI never says the whole plan succeeded when one required step failed.

## Context and retrieval

- Redis: bounded short-term conversation state, execution progress, reconnectable SSE cursor and expiring clarification state.
- PostgreSQL: durable conversations, AIActivity, PendingAction and business facts.
- pgvector: optional semantic retrieval of authorized CRM messages/notes after tenant/RBAC filters; similarity never bypasses access checks.
- Entity resolution favors explicit IDs and recent verified references. Ambiguous matches produce a choice/clarification.
- Prompt/context payloads are minimized and redacted; integration secrets never enter model context.

## Autonomous lead management

Automatic movement is not a prompt-level privilege. It requires an active `AutonomyPolicy` granted through HITL, scoped by organization, actor/service identity, pipelines, allowed transitions/tools, maximum batch size and expiry. Every event is re-evaluated against tenant, permissions, FSM and policy; confidence below threshold or any out-of-scope action becomes `CONFIRMATION_REQUIRED`. Each move records reason/evidence, AuditLog and AIActivity.

## AI onboarding

1. Receive business description after Organization creation.
2. Generate a schema-valid CRM Blueprint: pipeline, ordered stages, custom fields and automations.
3. Validate duplicate names, field keys/types, automation capabilities and integration prerequisites.
4. Render a read-only preview with warnings and affected object counts.
5. Create PendingAction bound to the blueprint hash.
6. On confirm, revalidate actor/tenant/blueprint version and apply in one transaction.
7. On cancel/expiry/failure, no partial CRM configuration remains.

## Analytics answers

The agent calls `get_analytics` with explicit period, comparison period and dimensions. Tool output includes definitions, filters, sample counts and data freshness. The response distinguishes measured facts from inference (for example, conversion fell after source mix changed). If data is insufficient, it says so and proposes a narrower query.

## Tool result and error semantics

Every result has status, typed data, affected entities/count, warnings, audit IDs and correlation IDs. Errors are classified as validation, not found (tenant-safe), permission, confirmation required, conflict/stale state, integration unavailable, dependency, database/internal or rate limited. The response must preserve the failure, identify the failed plan step and suggest a valid next action.

## SSE mapping

| Event | Meaning |
|---|---|
| `thinking` | Execution accepted; safe high-level status only, no hidden reasoning |
| `tool_started` | Registered tool execution started |
| `tool_progress` | Bounded progress/count update |
| `tool_completed` | Typed tool result summary |
| `confirmation_required` | PendingAction preview and expiry |
| `error` | Terminal or step failure with error code |
| `completed` | Terminal committed/read-only result |

Events carry monotonically increasing sequence numbers so the frontend can reconnect without duplicating state.

## Safety and observability

- Tool inputs/outputs are schema-validated before logging; secrets are redacted.
- Model/tool/framework versions are recorded for reproducibility.
- Correlate request, conversation, execution, tool and audit IDs.
- Evals must cover tool selection, clarification, no-SQL/no-arbitrary-tool behavior, tenant leakage, confirmation bypass, truthful failure and Russian-language CRM commands.

## Framework boundary

LangGraph is the baseline candidate for durable branching/resume; Pydantic v2 defines all boundaries. The graph framework is infrastructure, not a source of authorization. Replacing it must not alter registry, service, RBAC, tenant or HITL contracts.
