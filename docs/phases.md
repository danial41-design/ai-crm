# Implementation Phases — Universal AI-First CRM

Этот документ — единый источник состояния реализации проекта. Он объединяет
план PHASE 0–13, критерии готовности и фактический прогресс.

## Статусы

- **Готово** — scope фазы реализован и прошёл обязательные проверки.
- **В основном готово** — основной сценарий работает, но остались ограниченные задачи.
- **Частично** — существует рабочий фундамент, однако существенная часть scope не закрыта.
- **Не завершено** — присутствует только каркас или отдельные элементы.

## Общий quality gate

Фаза считается завершённой только после выполнения применимых проверок:

1. backend tests;
2. security tests;
3. lint;
4. typecheck;
5. production build;
6. миграция чистой базы данных;
7. проверка ключевого сценария фазы;
8. актуализация архитектурной и эксплуатационной документации.

---

## PHASE 0 — Analysis and Contracts

**Цель:** преобразовать ТЗ и master prompt в проверяемые архитектурные контракты до
начала реализации.

**Состав:**

- изучение `ТЗ.docx` и master prompt;
- requirements matrix;
- ERD и table catalog;
- `architecture.md`;
- Tool Registry specification;
- RBAC matrix;
- HITL matrix;
- multi-tenancy, security и AI architecture specifications;
- фиксация противоречий, допущений и отложенных решений.

**Definition of Done:** каждое требование имеет ID, критерий приёмки и ссылку на
архитектурное решение; AI не получает прямого доступа к SQL, filesystem или
произвольному HTTP; tenant, RBAC, audit и HITL описаны server-side.

**Текущий статус:** **Готово**.

**Осталось:** обновить в старых PHASE 0-документах формулировки «реализация ещё не
начата», поскольку проект уже перешёл к реализации.

## PHASE 1 — Infrastructure

**Цель:** создать воспроизводимую среду разработки и выполнения.

**Состав:**

- Docker Compose;
- PostgreSQL/pgvector;
- Redis;
- FastAPI backend;
- Next.js frontend;
- Celery worker;
- healthchecks, persistent volumes и `.env.example`.

**Definition of Done:** весь стек запускается одной командой, зависимости ожидают
healthchecks, данные PostgreSQL/Redis переживают перезапуск, secrets отсутствуют в Git.

**Текущий статус:** **Готово**.

## PHASE 2 — Database

**Цель:** реализовать tenant-aware модель данных и воспроизводимые миграции.

**Состав:**

- async SQLAlchemy models;
- UUID primary keys и timezone-aware timestamps;
- организации, пользователи, memberships, roles и permissions;
- CRM entities, pipelines, stages, transitions и automations;
- AuditLog, AIActivity, PendingAction и execution-related модели;
- Alembic migrations, FK, indexes и unique constraints.

**Definition of Done:** `alembic upgrade head` успешно работает на пустой БД; downgrade
и повторный upgrade проверены; tenant-owned таблицы имеют `organization_id`; связи и
ограничения защищают ключевые инварианты.

**Текущий статус:** **В основном готово**.

**Осталось:** автоматизировать clean-database migration test, проверить downgrade и
провести полный аудит индексов/FK/unique constraints по ERD.

## PHASE 3 — Authentication, Tenancy and RBAC

**Цель:** гарантировать идентификацию пользователя, изоляцию организаций и проверку
прав до выполнения бизнес-операции.

**Состав:**

- registration и login;
- безопасное хранение паролей;
- JWT access/refresh lifecycle;
- ActorContext и TenantContext только из server-side auth;
- Owner, Admin, Manager, Employee и Custom Roles;
- permission dependencies и cross-tenant denial;
- invitations, membership switching, revocation и audit.

**Definition of Done:** пользователь не может передать или подменить tenant; AI имеет
те же права, что actor; cross-tenant и privilege escalation tests проходят; token
rotation/revocation и rate limits документированы и протестированы.

**Текущий статус:** **Частично**.

**Реализовано:** register/login, password hashing, access JWT, memberships, базовый
RBAC, server-derived tenant и cross-tenant tests.

**Осталось:** refresh token rotation, logout/revocation, password reset, rate limiting,
полный invitation flow, organization switching, Custom Roles UI/API и threat-model gate.

## PHASE 4 — CRM Core

**Цель:** реализовать универсальное CRM-ядро без привязки к отрасли.

**Состав:**

- Contacts, Companies, Leads, Deals и Services;
- Tasks, Calendar Events, Messages и Templates;
- Employees/memberships;
- Pipelines, Stages и FSM transitions;
- Custom Fields и `custom_data`;
- CRUD, search, filters, sort, cursor pagination и optimistic locking;
- tenant validation всех связанных объектов.

**Definition of Done:** каждая сущность имеет tenant-aware lifecycle; переходы стадий
проходят FSM-проверку; UI и API поддерживают основные CRUD-сценарии; ошибки связей и
версий не приводят к частичным изменениям.

**Текущий статус:** **Частично**.

**Реализовано:** основные модели, API/services, leads, deals, pipelines/FSM, audit и
базовые страницы CRM.

**Осталось:** полноценные CRUD-формы, cursor pagination, расширенные фильтры/search,
optimistic locking для всех update, relation validation, полноценные messages/templates,
Custom Fields enforcement и runtime Custom Objects.

## PHASE 5 — Automations

**Цель:** выполнять конфигурируемые сценарии `Trigger → Condition → Delay → Action`
вне LLM и request lifecycle.

**Состав:**

- automation CRUD и versioning;
- domain event triggers;
- typed conditions;
- delayed jobs и scheduler;
- allowlisted actions через application services;
- retry/backoff, idempotency и execution ledger;
- pause/disable/cancel и audit;
- защита от циклов и runaway executions.

**Definition of Done:** событие создаёт ровно одно ожидаемое execution; worker повторно
загружает tenant/actor policy; повторная доставка не дублирует mutation; задержки,
ошибки, retries и отмена покрыты тестами.

**Текущий статус:** **Не завершено**.

**Реализовано:** модели и CRUD definitions, Redis/Celery wiring, worker entry point.

**Осталось:** trigger dispatcher, conditions, delays, actions, scheduler, execution
ledger, idempotency, retries, dead-letter/recovery и observability.

## PHASE 6 — AI Tool Layer

**Цель:** предоставить AI только версионированные, типизированные и разрешённые
backend tools.

**Состав:**

- полный allowlisted Tool Registry;
- отдельные Pydantic input/output schemas;
- permission, tenant, risk, confirmation, audit и idempotency metadata;
- service handler binding без SQL в adapter;
- execution envelope и стабильные error codes;
- preview для WRITE/DESTRUCTIVE/BULK;
- registry versioning, startup validation и eval coverage.

**Definition of Done:** каждый заявленный tool вызывается через domain service;
неизвестные аргументы отклоняются; destructive/bulk невозможно исполнить без HITL;
повтор idempotency key безопасен; Registry contract tests проходят для всех tools.

**Текущий статус:** **Частично**.

**Реализовано:** Registry v1, permissions/risk/confirmation, основные read/create/update/
move/delete/bulk handlers и HITL integration.

**Осталось:** индивидуальные typed schemas, полный descriptor metadata, idempotency
storage, единый output/error envelope, frozen bulk selection, truthful referential
preview, version routing и автоматические tests для каждого tool.

## PHASE 7 — AI Agent

**Цель:** превращать запрос пользователя в проверяемый план и исполнять его только
через Tool Registry.

**Состав:**

- intent detection;
- clarification вместо выдумывания обязательных данных;
- conversation context и durable execution state;
- multi-step planning с зависимостями;
- stop-on-failure, retry и compensation;
- tool result synthesis без ложного success;
- correlation IDs, traces и AIActivity;
- provider abstraction и model evals.

**Definition of Done:** агент не вызывает незарегистрированные tools; план можно
восстановить после сбоя; ошибка backend не превращается в «готово»; multi-step и
clarification scenarios проходят E2E/evals.

**Текущий статус:** **Частично**.

**Реализовано:** provider abstraction, structured command plan, allowlist check,
clarification field, последовательный вызов tools и AIActivity.

**Осталось:** полноценный conversation context, durable graph/state machine,
dependencies between steps, resumability, compensation, execution limits, richer
result synthesis, provider fallback и eval suite.

## PHASE 8 — Human in the Loop

**Цель:** не допускать рискованные изменения без информированного подтверждения.

**Состав:**

- risk classification;
- PendingAction с normalized payload/hash и expiry;
- truthful preview;
- confirm/cancel;
- повторная проверка actor, membership, permission, tenant и object versions;
- frozen affected set для bulk;
- bounded autonomy policies;
- atomic audit и replay protection.

**Definition of Done:** READ не требует подтверждения; WRITE следует policy; DELETE и
BULK всегда требуют подтверждения; confirm не принимает новые arguments; expired,
changed или unauthorized action fail closed.

**Текущий статус:** **В основном готово**.

**Реализовано:** risk levels, PendingAction, payload hash, expiry, preview, confirm,
cancel, permission/tenant checks и обязательный HITL для destructive/bulk.

**Осталось:** bounded autonomy policies, полноценная revalidation object versions и
affected set, richer impact preview, concurrent confirmation tests и UI списка pending
actions.

## PHASE 9 — AI Onboarding

**Цель:** создать CRM-конфигурацию из описания бизнеса только после preview и Apply.

**Состав:**

- business description;
- typed AI blueprint;
- pipeline/stages/custom fields/automations preview;
- редактирование и повторная генерация;
- Apply/Cancel через HITL;
- атомарное создание объектов;
- deterministic fallback без AI provider.

**Definition of Done:** preview не изменяет CRM; Apply создаёт всё атомарно; Cancel не
создаёт объектов; конфликт или ошибка откатывает весь blueprint.

**Текущий статус:** **В основном готово**.

**Реализовано:** description, typed blueprint, preview, PendingAction, atomic Apply,
fallback и связанный frontend flow.

**Осталось:** Cancel в onboarding UI, редактирование blueprint, regeneration, conflict
preview, duplicate strategy и расширенные rollback/E2E tests.

## PHASE 10 — Analytics and AI Insights

**Цель:** считать метрики backend-ом и позволять AI объяснять только подтверждённые
данные.

**Состав:**

- leads/deals/revenue/conversion/funnel metrics;
- period comparison и dimensions;
- response time, overdue tasks и stage aging;
- data freshness и metric definitions;
- AI analytics tools;
- evidence payload и объяснение причин без галлюцинаций;
- reporting/export layer.

**Definition of Done:** метрика воспроизводима SQL/service тестом; AI explanation
содержит period, dimensions, source/freshness и не добавляет неподтверждённые причины.

**Текущий статус:** **Частично**.

**Реализовано:** базовые CRM metrics, analytics endpoint/tool и dashboard cards.

**Осталось:** comparisons, dimensions, funnel/stage aging, metric catalog, evidence-
based AI explanations, exports и performance strategy.

## PHASE 11 — Frontend

**Цель:** предоставить полноценный адаптивный интерфейс для ручной и AI-first работы.

**Состав:**

- Landing, Loss Calculator и Onboarding Sandbox;
- registration/login/onboarding;
- dashboard;
- Contacts, Companies, Leads, Deals, Pipelines, Tasks и Calendar;
- Analytics, Automations и Settings;
- drag-and-drop Kanban;
- AI Operator, command palette, execution status и HITL UI;
- loading/error/empty states, accessibility и permission-aware navigation.

**Definition of Done:** основные сценарии выполняются без ручных API-вызовов;
responsive и accessibility checks проходят; UI не показывает ложный success и не
предлагает запрещённые actor-у действия.

**Текущий статус:** **Частично**.

**Реализовано:** все основные routes, landing, calculator, onboarding, dashboard,
entity lists, AI Operator и confirm/cancel flow.

**Осталось:** полноценные CRUD forms, drag-and-drop Kanban, filters/search/pagination,
pending-actions center, automation builder, settings/RBAC UI, notifications, route
guards, accessibility и responsive browser matrix.

## PHASE 12 — Testing

**Цель:** доказать корректность, безопасность и устойчивость системы.

**Состав:**

- unit/service/API tests;
- tenant isolation и RBAC security tests;
- FSM, audit, HITL и idempotency tests;
- automation worker tests;
- Playwright E2E;
- adversarial AI/tool tests;
- k6 load tests;
- migration, backup/restore и failure recovery tests.

**Definition of Done:** критические сценарии выполняются в CI; cross-tenant,
confirmation bypass и duplicate mutation невозможны; согласованные performance SLO
достигнуты.

**Текущий статус:** **Не завершено**.

**Реализовано:** 9 backend tests, базовые tenant/security/HITL/onboarding/registry
проверки, k6 smoke script и CI health smoke.

**Осталось:** полноценный Playwright suite, broad API/service coverage, automation и
multi-step tests, adversarial security tests, запуск k6 с thresholds в CI, migration и
backup restore tests, coverage/performance gates.

## PHASE 13 — Production

**Цель:** обеспечить безопасное развёртывание, наблюдаемость и восстановление.

**Состав:**

- multi-stage production images;
- production Compose или orchestration manifests;
- reverse proxy, TLS и network boundaries;
- secret manager и key rotation;
- CI/CD с security/deploy gates;
- logs, metrics, traces, alerts и error tracking;
- migrations, backup/restore, rollback и disaster recovery;
- deployment/operations/runbook документация.

**Definition of Done:** release разворачивается автоматически в staging; миграции и
rollback проверены; secrets не попадают в images/logs/Git; мониторинг обнаруживает
ошибки; backup restore drill успешно пройден.

**Текущий статус:** **Частично**.

**Реализовано:** production Docker images, Compose override, healthchecks, CI lint/
test/build, `.env.example`, backup/restore scripts и README.

**Осталось:** staging/production deployment, reverse proxy/TLS, secret manager, CD,
container/dependency/secret scanning, centralized observability, alerts, tested
rollback, backup restore drill и operational runbooks.

---

## Рекомендуемый порядок завершения

1. **PHASE 5:** automation engine и execution ledger.
2. **PHASE 6–8:** typed Tool Registry, durable AI execution и полная HITL revalidation.
3. **PHASE 12:** security, Playwright E2E, automation и load gates.
4. **PHASE 3:** production token lifecycle, rate limits и Custom Roles.
5. **PHASE 4/11:** закончить CRM CRUD и интерактивный UI.
6. **PHASE 10:** расширить analytics и evidence-based AI insights.
7. **PHASE 13:** deployment, observability, secrets, rollback и recovery.

## Правило обновления документа

После завершения значимой задачи необходимо:

1. обновить статус соответствующей фазы;
2. перенести пункт из «Осталось» в «Реализовано»;
3. добавить или обновить проверку, доказывающую результат;
4. зафиксировать новые ограничения или архитектурные решения;
5. не выставлять **Готово**, пока обязательный quality gate не зелёный.
