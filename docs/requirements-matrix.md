# Requirements Matrix — Universal AI-First CRM

Статус: PHASE 0 / architecture baseline
Источники: `ТЗ.docx` (главный), CODEX MASTER PROMPT (уточняющий)
Легенда покрытия: **Covered** — решение зафиксировано в документации; **Deferred** — предусмотрено архитектурой, реализация после MVP; **Decision required** — продуктовая развилка, не блокирующая PHASE 0.

## Матрица требований

| ID | Требование | Источник | Приёмочный критерий | Архитектурное покрытие | Статус |
|---|---|---|---|---|---|
| R-001 | Универсальное CRM-ядро, не привязанное к отрасли | ТЗ §1, §4, §29 | Нет доменных сущностей clinic/real-estate/beauty в core | `architecture.md`, `database.md` | Covered |
| R-002 | AI — оператор CRM, а не чат-бот | ТЗ §1–3 | AI читает и изменяет CRM только через разрешённые tools | `ai-architecture.md`, `tools.md` | Covered |
| R-003 | LLM без SQL, DB credentials, filesystem, arbitrary HTTP/Python | Master §13–14 | Среда модели предоставляет только Tool Registry | `security.md`, `ai-architecture.md` | Covered |
| R-004 | Modular feature-based backend | Master §4 | Business logic находится в module services, не в агенте | `architecture.md` | Covered |
| R-005 | PostgreSQL, async SQLAlchemy, Alembic, UUID, tz-aware timestamps | Master §2, §8 | Все таблицы имеют UUID и корректные timestamps; миграции воспроизводимы | `database.md` | Covered |
| R-006 | Полная tenant isolation | ТЗ §5; Master §6 | Любой tenant-owned запрос использует auth-derived tenant; cross-tenant tests проходят | `multi-tenancy.md`, `security.md` | Covered |
| R-007 | Нельзя доверять `organization_id` от UI/LLM | Master §6 | Tenant берётся только из серверного auth context | `multi-tenancy.md` | Covered |
| R-008 | RBAC: Owner, Admin, Manager, Employee, затем Custom Roles | ТЗ §18; Master §7 | Централизованные Permission/Role/RolePermission/UserRole | `security.md`, `database.md` | Covered |
| R-009 | AI ограничен правами текущего пользователя | ТЗ §18 | Tool до service выполняет permission check от actor user | `security.md`, `tools.md` | Covered |
| R-010 | Organization onboarding | ТЗ §6 | Создаются name/country/city/timezone/currency/business_type/owner | `architecture.md`, `database.md` | Covered |
| R-011 | AI onboarding: description → blueprint → preview → apply/cancel | ТЗ §7; Master §23 | До apply нет CRM-изменений; apply атомарен; cancel не меняет данные | `ai-architecture.md`, `hitl.md` | Covered |
| R-012 | CRM Core entities | ТЗ §4, §28 | Все перечисленные сущности имеют tenant-aware lifecycle | `database.md` | Covered |
| R-013 | Custom Fields и `custom_data` JSONB | ТЗ §22; Master §8 | Metadata валидирует значения; AI может создать поле через tool | `database.md`, `tools.md` | Covered |
| R-014 | Расширение Custom Objects без переписывания core | ТЗ §23; Master §24 | Metadata/configuration layer имеет совместимую точку расширения | `database.md`, `architecture.md` | Deferred |
| R-015 | Неограниченное число pipelines/stages; stages не hardcoded | ТЗ §9 | Порядок уникален в pipeline; stage принадлежит pipeline и tenant | `database.md` | Covered |
| R-016 | FSM валидация переходов | Master §12 | Запрещённый transition отклоняется до изменения БД | `architecture.md`, `database.md` | Covered |
| R-017 | `move_lead` с 10 backend-проверками | ТЗ §12; Master §11 | Tenant, permission, pipeline/stage/FSM проверки + atomic logs | `tools.md`, `architecture.md` | Covered |
| R-018 | Автоматическое управление лидами с контекстом | ТЗ §10–11 | Переходы объяснимы, разрешены политикой и учитывают conversation context | `ai-architecture.md`, `hitl.md` | Covered |
| R-019 | Полный allowlisted AI Tool Registry | ТЗ §14; Master §13 | Typed input/output, permission/risk/audit/tenant metadata у каждого tool | `tools.md` | Covered |
| R-020 | Clarification вместо выдумывания данных | ТЗ §16; Master §16 | При отсутствии required input tool не вызывается; сохраняется pending context | `ai-architecture.md` | Covered |
| R-021 | Multi-step execution | ТЗ §15; Master §17 | Зависимости шагов, stop-on-failure, transaction/compensation | `ai-architecture.md`, `architecture.md` | Covered |
| R-022 | HITL для WRITE/DESTRUCTIVE/BULK | ТЗ §17; Master §15 | Pending action, preview, expiry, cancel, confirm и повторная валидация | `hitl.md` | Covered |
| R-023 | Удаление/массовые операции всегда подтверждаются | ТЗ §17 | Confirmation bypass tests проходят | `hitl.md`, `security.md` | Covered |
| R-024 | AuditLog для каждого изменения | ТЗ §25; Master §20 | old/new/reason/source/actor/timestamp пишутся в одной транзакции | `database.md`, `architecture.md` | Covered |
| R-025 | AIActivity отдельно от AuditLog | ТЗ §26; Master §19 | Сохраняются request/intent/plan/tool calls/results/changes/error | `database.md`, `ai-architecture.md` | Covered |
| R-026 | Automations: Trigger → Condition → Delay → Action | ТЗ §19 | CRUD через services; delayed execution только worker | `architecture.md`, `database.md`, `tools.md` | Covered |
| R-027 | Redis + worker для delayed jobs | Master §21 | AI планирует, backend enqueue; worker исполняет идемпотентно | `architecture.md` | Covered |
| R-028 | Analytics и AI explanation по реальным данным | ТЗ §20–21 | Метрики считаются backend; AI объясняет tool results, не выдумывает данные | `tools.md`, `ai-architecture.md` | Covered |
| R-029 | Dashboard/Kanban/configurable UI | ТЗ §24; Master §25–28 | Заданные routes/cards/drag-and-drop/AI status предусмотрены | `architecture.md` | Covered |
| R-030 | Landing, Loss Calculator, Onboarding Sandbox | Master §26 | Preview не создаёт CRM-объекты; UI соответствует составу секций | `architecture.md` | Covered |
| R-031 | SSE execution stream | Master §29 | Поддержаны seven event types и terminal state | `architecture.md`, `ai-architecture.md` | Covered |
| R-032 | Typed/authenticated/tenant/permission-aware API + OpenAPI | Master §30 | Every protected endpoint проходит dependencies и документирован | `architecture.md`, `security.md` | Covered |
| R-033 | Ошибка backend не превращается в «Готово» | ТЗ §27; Master §31 | Error envelope маппится в честный ответ и next step | `ai-architecture.md`, `tools.md` | Covered |
| R-034 | Атомарность связанных изменений | Master §32 | Onboarding/move/multi-write используют transaction; rollback на critical failure | `architecture.md`, `database.md` | Covered |
| R-035 | End-to-end observability | Master §33 | request/conversation/tool/audit IDs коррелируют logs/traces | `architecture.md`, `ai-architecture.md` | Covered |
| R-036 | Backend/security/E2E/load testing | Master §34 | pytest, Playwright, k6 suites покрывают перечисленные сценарии | `architecture.md`, `security.md` | Covered |
| R-037 | Docker Compose: postgres/redis/backend/frontend/worker | Master §35 | Healthchecks и persistent storage; production builds | `architecture.md` | Covered |
| R-038 | CI/CD без secrets в git | Master §36–37 | ci/e2e/deploy gates и `.env.example`; secret scanning policy | `architecture.md`, `security.md` | Covered |
| R-039 | Production docs | Master §38 | Семь docs + README разделы перед финалом | Этот комплект PHASE 0 | Covered |
| R-040 | PHASE gates: test/lint/typecheck/build/architecture review | Master §39–40 | Следующая фаза не начинается при красном gate | `architecture.md` | Covered |

## Трассировка главных сценариев

| Сценарий | Requirements | Основные компоненты | Главный риск | Проверка |
|---|---|---|---|---|
| AI onboarding | R-010, R-011, R-022, R-034 | AI Orchestrator, Blueprint Service, HITL, transaction | Частично применённая конфигурация | Cancel/no-op и rollback E2E |
| Перемещение лида | R-015–R-018, R-024 | `move_lead`, Tenant/RBAC/FSM, Lead Service | Cross-tenant или запрещённый переход | Security + FSM + audit tests |
| Массовое перемещение | R-018, R-022–R-023 | Search snapshot, PendingAction, bulk service | TOCTOU и неверный affected set | Frozen criteria + revalidation + count delta preview |
| Аналитика «почему упали продажи» | R-028, R-033 | Analytics Service, read tools, AI synthesis | Галлюцинация причины | Evidence payload + date/source dimensions |
| Delayed follow-up | R-026–R-027 | Automation Service, Redis, worker | Повторное выполнение | Idempotency key + execution ledger |

## Открытые решения перед реализацией

1. **Celery или SAQ** — ТЗ допускает оба; baseline рекомендует Celery из-за зрелой retry/monitoring экосистемы. Окончательный выбор в PHASE 1.
2. **PydanticAI или LangGraph** — baseline рекомендует LangGraph для durable multi-step state и Pydantic models на границах. Можно заменить без изменения tool contracts.
3. **User в одной или нескольких организациях** — ТЗ описывает текущую Organization, но Custom Roles лучше совместимы с membership model. ERD использует `organization_memberships`; UI MVP может разрешить одну активную membership.
4. **Автономные WRITE** — разрешены только после явного включения bounded policy; детали зафиксированы в `hitl.md`.
5. **Custom Objects** — предусмотрена metadata extension point; полноценный runtime-конструктор объектов не входит в первый MVP ТЗ.

## PHASE 0 compliance check

- Все сущности ТЗ отражены в ERD/table catalog.
- Tool Registry закрывает исходный список и отмечает дополнительные bulk/delete tools, необходимые для заявленных сценариев.
- RBAC, tenant isolation и HITL применяются backend-side и до business service.
- AI не имеет прямого доступа к данным или неограниченным execution surfaces.
- AuditLog и AIActivity разделены.
- Противоречие autonomous lead management vs WRITE confirmation разрешено через заранее подтверждённую scoped policy.
- Реализация, миграции и production claims в PHASE 0 отсутствуют.
