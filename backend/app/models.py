from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON().with_variant(JSONB, "postgresql")}


class UUIDPKMixin:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TenantMixin:
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )


class MembershipStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INVITED = "INVITED"
    DISABLED = "DISABLED"


class RiskLevel(StrEnum):
    READ = "READ"
    WRITE = "WRITE"
    DESTRUCTIVE = "DESTRUCTIVE"
    BULK = "BULK"


class ExecutionState(StrEnum):
    """AI orchestrator graph states (docs/ai-architecture.md)."""

    RECEIVED = "RECEIVED"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    PLANNED = "PLANNED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ToolExecutionState(StrEnum):
    STARTED = "STARTED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    SKIPPED = "SKIPPED"


class PendingTaskState(StrEnum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class OutboxState(StrEnum):
    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    FAILED = "FAILED"


class AutomationExecutionState(StrEnum):
    SCHEDULED = "SCHEDULED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class LedgerState(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class PendingState(StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    EXECUTING = "EXECUTING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"


class KnowledgeStatus(StrEnum):
    """Where an uploaded material is in the extraction pipeline."""

    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


class AutopilotDraftStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    REJECTED = "REJECTED"


class User(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    full_name: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    #: Stamped on every successful login. «Доступ в CRM» shows it as "Сегодня,
    #: 15:32"; `None` means the account has never been used, which is the single
    #: most useful thing to know about an invited employee.
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    memberships: Mapped[list[OrganizationMembership]] = relationship(back_populates="user")


class Organization(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2))
    city: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3))
    business_type: Mapped[str] = mapped_column(String(120))
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)


class OrganizationMembership(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "organization_memberships"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[MembershipStatus] = mapped_column(
        Enum(MembershipStatus), default=MembershipStatus.ACTIVE
    )
    #: Per-organization details of the person: gender, phone, the branches they
    #: work in. On the membership rather than the user because one person may
    #: belong to two organizations with different branches in each.
    profile: Mapped[dict[str, Any]] = mapped_column(default=dict)
    user: Mapped[User] = relationship(back_populates="memberships")
    roles: Mapped[list[Role]] = relationship(secondary="user_roles", lazy="selectin")


class Role(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("organization_id", "key"),)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120))
    #: Seniority, used to stop a role editing one at or above its own level.
    #: OWNER 1000 / ADMIN 800 / MANAGER 500 / EMPLOYEE 100; custom roles pick
    #: their own. Comparisons are the only meaning it carries.
    rank: Mapped[int] = mapped_column(default=100, server_default="100")
    #: True for the roles an organization is bootstrapped with, and shown as
    #: «Стандартная». It records where the role came from and nothing else: a
    #: standard role is edited, renamed, copied and deleted like any other. What
    #: an organization is actually protected from is losing every member holding
    #: administrative rights, which is checked against the rights themselves.
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    #: Which preset the role was last filled from, or NULL for a hand-built one.
    #: Presentation only -- it is never consulted when deciding what a member may
    #: do, so a role that diverged from its preset is still exactly its own
    #: permissions.
    template: Mapped[str | None] = mapped_column(String(32), default=None)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    #: Which sections of the workspace this role may open, as menu keys. Empty
    #: means "everything the permissions already allow" -- the state every role
    #: created before this column existed is in, so nobody loses a section on
    #: upgrade.
    menu_items: Mapped[list[str]] = mapped_column(JSON, default=list)
    permissions: Mapped[list[Permission]] = relationship(
        secondary="role_permissions", lazy="selectin"
    )


class Permission(Base, UUIDPKMixin):
    __tablename__ = "permissions"
    key: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str] = mapped_column(String(255), default="")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True
    )


class UserRole(Base):
    __tablename__ = "user_roles"
    membership_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )


class Company(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "companies"
    name: Mapped[str] = mapped_column(String(200), index=True)
    website: Mapped[str | None] = mapped_column(String(500))
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(320))
    responsible_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL")
    )
    custom_data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Contact(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint("organization_id", "phone", name="uq_contacts_organization_phone"),
    )
    first_name: Mapped[str] = mapped_column(String(120), index=True)
    last_name: Mapped[str | None] = mapped_column(String(120), index=True)
    email: Mapped[str | None] = mapped_column(String(320), index=True)
    phone: Mapped[str | None] = mapped_column(String(50), index=True)
    # Channel handles are kept apart from `phone`: the number a client is filed under is
    # not always the number they message from, and an Instagram or Telegram handle is
    # not a phone number at all.
    whatsapp: Mapped[str | None] = mapped_column(String(50), index=True)
    telegram: Mapped[str | None] = mapped_column(String(120))
    instagram: Mapped[str | None] = mapped_column(String(120))
    # Attributes of the person, not of the deal: the client list filters on the
    # birthday month, which a value buried in `custom_data` could not answer.
    birth_date: Mapped[date | None] = mapped_column(Date, index=True)
    #: Free-form rather than an enum. The set of answers an organization needs is
    #: theirs to decide, and a column constraint here would be a schema migration
    #: every time it changed.
    gender: Mapped[str | None] = mapped_column(String(16))
    #: Set when the client is an organization rather than an individual — the
    #: "юр. лицо" case. Absence of a company is what makes a contact a "физ. лицо".
    company_id: Mapped[UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"))
    responsible_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL")
    )
    custom_data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Pipeline(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "pipelines"
    __table_args__ = (UniqueConstraint("organization_id", "name", "entity_type"),)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[str] = mapped_column(String(32), default="lead")
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)
    stages: Mapped[list[PipelineStage]] = relationship(
        back_populates="pipeline", cascade="all, delete-orphan", order_by="PipelineStage.position"
    )


class PipelineStage(Base, UUIDPKMixin, TenantMixin):
    __tablename__ = "pipeline_stages"
    __table_args__ = (
        UniqueConstraint("pipeline_id", "position"),
        UniqueConstraint("pipeline_id", "name"),
    )
    pipeline_id: Mapped[UUID] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    position: Mapped[int]
    probability: Mapped[int] = mapped_column(default=0)
    type: Mapped[str] = mapped_column(String(32), default="OPEN")
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)
    pipeline: Mapped[Pipeline] = relationship(back_populates="stages")


class PipelineTransition(Base, UUIDPKMixin, TenantMixin):
    __tablename__ = "pipeline_transitions"
    __table_args__ = (UniqueConstraint("source_stage_id", "target_stage_id"),)
    pipeline_id: Mapped[UUID] = mapped_column(ForeignKey("pipelines.id", ondelete="CASCADE"))
    source_stage_id: Mapped[UUID] = mapped_column(
        ForeignKey("pipeline_stages.id", ondelete="CASCADE")
    )
    target_stage_id: Mapped[UUID] = mapped_column(
        ForeignKey("pipeline_stages.id", ondelete="CASCADE")
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    conditions: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Lead(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "leads"
    __table_args__ = (
        Index("ix_leads_tenant_pipeline_stage", "organization_id", "pipeline_id", "stage_id"),
    )
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    company_id: Mapped[UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"))
    pipeline_id: Mapped[UUID] = mapped_column(ForeignKey("pipelines.id", ondelete="RESTRICT"))
    stage_id: Mapped[UUID] = mapped_column(ForeignKey("pipeline_stages.id", ondelete="RESTRICT"))
    responsible_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(200))
    source: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    notes: Mapped[str | None] = mapped_column(Text)
    custom_data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    ai_paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    version: Mapped[int] = mapped_column(default=1)


class Deal(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "deals"
    lead_id: Mapped[UUID | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    company_id: Mapped[UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"))
    pipeline_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="RESTRICT")
    )
    stage_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pipeline_stages.id", ondelete="RESTRICT")
    )
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    responsible_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL")
    )
    custom_data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    version: Mapped[int] = mapped_column(default=1)


class Service(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "services"
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    custom_data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Product(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "products"
    name: Mapped[str] = mapped_column(String(200))
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    custom_data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Task(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "tasks"
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    priority: Mapped[str] = mapped_column(String(32), default="NORMAL")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    assignee_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL")
    )
    entity_type: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[UUID | None]


class Event(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "events"
    title: Mapped[str] = mapped_column(String(240))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64))
    location: Mapped[str | None] = mapped_column(String(500))
    entity_type: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[UUID | None]


class Activity(Base, UUIDPKMixin, TenantMixin):
    __tablename__ = "activities"
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[UUID]
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Message(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "external_id", name="uq_messages_organization_external_id"
        ),
    )
    channel: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(16))
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    lead_id: Mapped[UUID | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    #: "voice" for a transcribed WhatsApp voice note; null for ordinary text. Kept
    #: as a plain nullable string rather than an enum so a future media kind (image,
    #: document) never needs a migration, only a new value.
    media_type: Mapped[str | None] = mapped_column(String(32), default=None)
    external_id: Mapped[str | None] = mapped_column(String(255))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Template(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "templates"
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(32))
    channel: Mapped[str | None] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    variables_schema: Mapped[dict[str, Any]] = mapped_column(default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Notification(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "notifications"
    recipient_membership_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Integration(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "integrations"
    provider: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="DISCONNECTED")
    credential_ref: Mapped[str | None] = mapped_column(String(500))
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    last_error: Mapped[str | None] = mapped_column(Text)


class OutboxEvent(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """Domain event written inside the mutation transaction and relayed after commit."""

    __tablename__ = "outbox_events"
    __table_args__ = (Index("ix_outbox_events_queue", "state", "available_at"),)
    event_type: Mapped[str] = mapped_column(String(120), index=True)
    aggregate_type: Mapped[str] = mapped_column(String(64))
    aggregate_id: Mapped[UUID]
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), default=None
    )
    actor_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )
    source: Mapped[str] = mapped_column(String(32), default="USER")
    state: Mapped[OutboxState] = mapped_column(
        Enum(OutboxState), default=OutboxState.PENDING, index=True
    )
    attempts: Mapped[int] = mapped_column(default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)


class CustomField(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "custom_fields"
    __table_args__ = (UniqueConstraint("organization_id", "entity_type", "key"),)
    entity_type: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    field_type: Mapped[str] = mapped_column(String(32))
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Automation(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "automations"
    name: Mapped[str] = mapped_column(String(200))
    #: The membership whose live permissions the worker revalidates before every run.
    created_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    status: Mapped[str] = mapped_column(String(32), default="DRAFT")
    trigger: Mapped[dict[str, Any]] = mapped_column(default=dict)
    conditions: Mapped[dict[str, Any]] = mapped_column(default=dict)
    delay: Mapped[dict[str, Any]] = mapped_column(default=dict)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    version: Mapped[int] = mapped_column(default=1)


class AutomationExecution(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """One automation firing for one outbox event."""

    __tablename__ = "automation_executions"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_automation_executions_idempotency"
        ),
        Index("ix_automation_executions_due", "state", "scheduled_at"),
    )
    automation_id: Mapped[UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE"), index=True
    )
    outbox_event_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("outbox_events.id", ondelete="SET NULL"), default=None
    )
    principal_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )
    idempotency_key: Mapped[str] = mapped_column(String(160))
    trigger_event: Mapped[str] = mapped_column(String(120))
    event_payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    state: Mapped[AutomationExecutionState] = mapped_column(
        Enum(AutomationExecutionState), default=AutomationExecutionState.SCHEDULED
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    attempts: Mapped[int] = mapped_column(default=0)
    action_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)


class ExecutionLedger(Base, UUIDPKMixin, TenantMixin):
    """Exactly-once gate for worker jobs, keyed by a caller-supplied idempotency key."""

    __tablename__ = "execution_ledger"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_execution_ledger_key"),
    )
    idempotency_key: Mapped[str] = mapped_column(String(160))
    job_name: Mapped[str] = mapped_column(String(120))
    state: Mapped[LedgerState] = mapped_column(Enum(LedgerState), default=LedgerState.RUNNING)
    attempts: Mapped[int] = mapped_column(default=1)
    result: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class AuditLog(Base, UUIDPKMixin):
    __tablename__ = "audit_logs"
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(120))
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[UUID | None]
    old_values: Mapped[dict[str, Any] | None]
    new_values: Mapped[dict[str, Any] | None]
    reason: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String(64))
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AIConversation(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_conversations"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE")
    context: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AIActivity(Base, UUIDPKMixin, TenantMixin):
    __tablename__ = "ai_activities"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="SET NULL")
    )
    user_request: Mapped[str] = mapped_column(Text)
    detected_intent: Mapped[str | None] = mapped_column(String(120))
    plan: Mapped[dict[str, Any] | None]
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    tool_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    changes: Mapped[dict[str, Any] | None]
    result: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AIConversationMessage(Base, UUIDPKMixin, TenantMixin):
    __tablename__ = "ai_conversation_messages"
    __table_args__ = (Index("ix_ai_conversation_messages_thread", "conversation_id", "created_at"),)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE")
    )
    execution_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_executions.id", ondelete="SET NULL"), default=None
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AIExecution(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """One orchestrator run: the durable record behind AIActivity and the SSE stream."""

    __tablename__ = "ai_executions"
    __table_args__ = (Index("ix_ai_executions_conversation", "conversation_id", "created_at"),)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE")
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    membership_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="CASCADE")
    )
    request_id: Mapped[str | None] = mapped_column(String(64), default=None)
    user_message: Mapped[str] = mapped_column(Text)
    state: Mapped[ExecutionState] = mapped_column(
        Enum(ExecutionState), default=ExecutionState.RECEIVED
    )
    detected_intent: Mapped[str | None] = mapped_column(String(120), default=None)
    confidence: Mapped[float | None] = mapped_column(default=None)
    plan: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    response: Mapped[str | None] = mapped_column(Text, default=None)
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    pending_action_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pending_actions.id", ondelete="SET NULL"), default=None
    )
    pending_task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_pending_tasks.id", ondelete="SET NULL"), default=None
    )
    model: Mapped[str | None] = mapped_column(String(80), default=None)
    framework: Mapped[str | None] = mapped_column(String(80), default=None)
    last_sequence: Mapped[int] = mapped_column(default=0)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class AIToolExecution(Base, UUIDPKMixin, TenantMixin):
    """One plan step. Arguments are stored redacted; results are summaries, not raw rows."""

    __tablename__ = "ai_tool_executions"
    __table_args__ = (Index("ix_ai_tool_executions_run", "execution_id", "sequence"),)
    execution_id: Mapped[UUID] = mapped_column(ForeignKey("ai_executions.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column()
    step_id: Mapped[str] = mapped_column(String(40))
    tool_key: Mapped[str] = mapped_column(String(120))
    tool_version: Mapped[str] = mapped_column(String(32))
    risk_level: Mapped[RiskLevel] = mapped_column(Enum(RiskLevel))
    atomic_group: Mapped[str | None] = mapped_column(String(40), default=None)
    arguments: Mapped[dict[str, Any]] = mapped_column(default=dict)
    state: Mapped[ToolExecutionState] = mapped_column(
        Enum(ToolExecutionState), default=ToolExecutionState.STARTED
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    affected_count: Mapped[int] = mapped_column(default=0)
    audit_ids: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    pending_action_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pending_actions.id", ondelete="SET NULL"), default=None
    )
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    duration_ms: Mapped[int | None] = mapped_column(default=None)


class AIPendingTask(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """Clarification state: what the agent already knows and what it still must ask for."""

    __tablename__ = "ai_pending_tasks"
    __table_args__ = (Index("ix_ai_pending_tasks_open", "conversation_id", "state"),)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE")
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    membership_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="CASCADE")
    )
    original_request: Mapped[str] = mapped_column(Text)
    detected_intent: Mapped[str | None] = mapped_column(String(120), default=None)
    question: Mapped[str] = mapped_column(Text)
    known_fields: Mapped[dict[str, Any]] = mapped_column(default=dict)
    missing_fields: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    state: Mapped[PendingTaskState] = mapped_column(
        Enum(PendingTaskState), default=PendingTaskState.OPEN
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class PendingAction(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    __tablename__ = "pending_actions"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_pending_actions_idempotency"
        ),
        Index("ix_pending_actions_actor_state", "organization_id", "actor_membership_id", "state"),
    )
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    actor_membership_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="CASCADE")
    )
    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="SET NULL"), default=None
    )
    execution_id: Mapped[UUID] = mapped_column(default=uuid4, unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), default=lambda: uuid4().hex)
    tool_key: Mapped[str] = mapped_column(String(120))
    tool_version: Mapped[str] = mapped_column(String(32), default="1")
    command: Mapped[dict[str, Any]]
    payload_hash: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text)
    preview: Mapped[dict[str, Any]] = mapped_column(default=dict)
    warnings: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    affected_count: Mapped[int] = mapped_column(default=0)
    affected_entities: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    criteria: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    selection_fingerprint: Mapped[str | None] = mapped_column(String(64), default=None)
    risk_level: Mapped[RiskLevel] = mapped_column(Enum(RiskLevel))
    state: Mapped[PendingState] = mapped_column(Enum(PendingState), default=PendingState.PENDING)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    result: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    version: Mapped[int] = mapped_column(default=1)


class SemanticFact(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """One current known fact about a contact, lead or organization.

    Holds the current value only, not a history: a later turn that learns a better
    answer overwrites this row rather than appending to it, the same way a human
    operator's own notes would be corrected rather than journaled.

    ``scope`` is a plain string, not an enum column: its valid values are owned by
    ``app.modules.pipelines.stage_config.FactScope`` (the application layer), and
    models.py stays free of that dependency so it remains import-safe on its own.
    """

    __tablename__ = "semantic_facts"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "scope",
            "subject_id",
            "fact_key",
            name="uq_semantic_facts_subject_key",
        ),
    )
    scope: Mapped[str] = mapped_column(String(20))
    #: The contact, lead or organization this fact is about. Not a foreign key: the
    #: three subject tables differ by scope, and a fact must survive its subject
    #: being read through any of them.
    subject_id: Mapped[UUID]
    fact_key: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    #: "explicit" (the client stated it) or "inferred" (the model read it between
    #: the lines). ``StageConfig.RequiredField.accept_inferred`` decides whether an
    #: inferred fact alone satisfies a required field or still needs to be asked.
    source: Mapped[str] = mapped_column(String(16))


class LeadAutopilotState(Base, UUIDPKMixin, TenantMixin):
    """Per-lead bookkeeping the autopilot needs across turns, kept out of ``Lead``
    itself so its own high-churn updates never compete with manual edits' optimistic
    locking on the lead row."""

    __tablename__ = "lead_autopilot_state"
    __table_args__ = (
        UniqueConstraint("lead_id", name="uq_lead_autopilot_state_lead"),
        Index("ix_lead_autopilot_state_due", "organization_id", "touch_status", "next_attempt_at"),
    )
    lead_id: Mapped[UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    #: The stage this progress belongs to. A stage change resets asked questions and
    #: the touch counter: a new stage is a new conversation goal.
    stage_id: Mapped[UUID] = mapped_column(ForeignKey("pipeline_stages.id", ondelete="CASCADE"))
    asked_question_keys: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=list
    )
    touches_sent: Mapped[int] = mapped_column(default=0)
    last_touch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_incoming_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    #: The first successful outbound message (AI or operator). While this is null the
    #: lead belongs to the first-contact queue; it is not a permanent UI label.
    first_touch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    #: ``scheduled_for`` is the original promised due date. It never moves merely
    #: because capacity was exhausted, so overdue work remains visible and sortable.
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    #: The next concrete worker attempt. This may move after a quota or transient
    #: failure without hiding the original due date above.
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    touch_status: Mapped[str] = mapped_column(String(24), default="PLANNED")
    schedule_source: Mapped[str] = mapped_column(String(24), default="STAGE")
    followup_plan: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=dict, server_default="{}"
    )
    touch_sequence_step: Mapped[int] = mapped_column(default=0)
    retry_count: Mapped[int] = mapped_column(default=0)
    last_touch_error: Mapped[str | None] = mapped_column(Text, default=None)
    attention_required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    attention_reason: Mapped[str | None] = mapped_column(Text, default=None)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LeadTouchEvent(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """Immutable timeline for planned, delayed, sent and failed AI touches."""

    __tablename__ = "lead_touch_events"
    __table_args__ = (
        Index("ix_lead_touch_events_lead_created", "lead_id", "created_at"),
        Index("ix_lead_touch_events_org_created", "organization_id", "created_at"),
    )
    lead_id: Mapped[UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(40))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    reason: Mapped[str | None] = mapped_column(Text, default=None)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), default=dict
    )


class KnowledgeAsset(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """One company material the AI may quote from and, when allowed, send to a client.

    The original file is kept outside the database under a server-generated
    ``storage_key``; the uploaded name is display metadata only, so a crafted filename
    can never decide where bytes land. ``extracted_text`` is the searchable projection
    and is what the model reads - the binary is never sent to an LLM.
    """

    __tablename__ = "knowledge_assets"
    __table_args__ = (
        Index("ix_knowledge_assets_org_status", "organization_id", "status"),
        # The same file uploaded twice is one material, not two the AI could send in a
        # row believing they are different documents.
        UniqueConstraint("organization_id", "checksum", name="uq_knowledge_assets_checksum"),
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, default=None)
    #: Coarse family (document, spreadsheet, image, audio, video, text). Drives which
    #: extractor runs and how the material is described to the model.
    kind: Mapped[str] = mapped_column(String(16))
    media_type: Mapped[str] = mapped_column(String(160))
    file_name: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(500))
    byte_size: Mapped[int] = mapped_column(default=0)
    checksum: Mapped[str] = mapped_column(String(64))
    status: Mapped[KnowledgeStatus] = mapped_column(
        Enum(KnowledgeStatus), default=KnowledgeStatus.PROCESSING
    )
    error: Mapped[str | None] = mapped_column(Text, default=None)
    extracted_text: Mapped[str | None] = mapped_column(Text, default=None)
    tags: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    #: Whether the AI may attach this file to a client message at all. Off by default:
    #: an internal price sheet becomes sendable only when someone says so.
    sendable: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Whether the autopilot's own first-contact message (touch.py, not the manual
    #: draft dialog) should attach this file automatically. Requires ``sendable`` too
    #: -- this flag alone does not bypass that rule, it only opts a sendable material
    #: into the one place nothing was choosing an attachment before.
    auto_attach_first_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    send_conditions: Mapped[str | None] = mapped_column(Text, default=None)
    uploaded_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    version: Mapped[int] = mapped_column(default=1)


class KnowledgeChunk(Base, UUIDPKMixin, TenantMixin):
    """A retrievable slice of one material.

    Retrieval works on chunks rather than whole documents so a 40-page catalogue can
    contribute two paragraphs to a prompt instead of forty pages.
    """

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        Index("ix_knowledge_chunks_asset", "asset_id", "position"),
        Index("ix_knowledge_chunks_org", "organization_id"),
    )
    asset_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_assets.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(default=0)
    content: Mapped[str] = mapped_column(Text)
    #: Lowercased, punctuation-free copy of ``content`` used for the SQL prefilter.
    #: Stored rather than computed per query so the scan stays one index-friendly LIKE.
    search_text: Mapped[str] = mapped_column(Text, default="")


class KnowledgeDelivery(Base, UUIDPKMixin, TenantMixin):
    """Ledger of which material has already reached which client.

    This is the anti-repeat rule in table form: the unique constraint is what stops the
    same catalogue being sent to the same person twice, whatever the model proposes.
    """

    __tablename__ = "knowledge_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "asset_id", "contact_id", name="uq_knowledge_delivery_target"
        ),
    )
    asset_id: Mapped[UUID] = mapped_column(ForeignKey("knowledge_assets.id", ondelete="CASCADE"))
    contact_id: Mapped[UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), default=None
    )
    external_id: Mapped[str | None] = mapped_column(String(255), default=None)
    sent_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ConversationSummary(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """Compressed memory of the older half of one client conversation.

    Recent turns go to the model verbatim; everything before them is folded in here so a
    two-year thread costs a paragraph instead of a prompt. ``covered_message_id`` is what
    makes the cache safe to reuse: it is regenerated only once newer messages exist.
    """

    __tablename__ = "conversation_summaries"
    __table_args__ = (
        UniqueConstraint("organization_id", "contact_id", name="uq_conversation_summary_contact"),
    )
    contact_id: Mapped[UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    summary: Mapped[str] = mapped_column(Text)
    covered_message_id: Mapped[UUID | None] = mapped_column(default=None)
    covered_count: Mapped[int] = mapped_column(default=0)


class AutopilotDraft(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """One AI-drafted outbound message held for a human's send/reject decision.

    Exists only when the organization runs the autopilot in "drafts only" mode:
    what the engine would otherwise have sent immediately (a first contact or a
    reminder) is written here instead, so a reviewer sees the exact text before
    anything reaches a real client. Deliberately not a PendingAction/HITL
    confirmation -- those expire in minutes by design (settings.hitl_ttl_seconds),
    which is right for confirming a chat command but wrong for a review queue
    meant to hold hundreds of drafts for as long as it takes a person to work
    through them.
    """

    __tablename__ = "autopilot_drafts"
    __table_args__ = (Index("ix_autopilot_drafts_org_status", "organization_id", "status"),)
    lead_id: Mapped[UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    contact_id: Mapped[UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text)
    #: What produced this draft, surfaced in the queue so a reviewer can tell a
    #: cold first contact from a stalled-conversation reminder at a glance.
    kind: Mapped[str] = mapped_column(String(20))
    #: The knowledge material the engine picked to go out with this draft, if any --
    #: re-validated (sendable, ready, not already sent to this contact) at send time,
    #: the same as every other attachment path.
    attachment_asset_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("knowledge_assets.id", ondelete="SET NULL"), default=None
    )
    status: Mapped[AutopilotDraftStatus] = mapped_column(
        Enum(AutopilotDraftStatus), default=AutopilotDraftStatus.PENDING
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    resolved_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )


# Domain models live with their modules. Re-exporting keeps the established
# ``from app.models import ...`` contract while avoiding one ever-growing file.
from app.modules.calls.models import VoiceTestCall, VoiceTestCallEvent  # noqa: E402,F401
from app.modules.finance.models import FinanceRecord  # noqa: E402,F401
from app.modules.integrations.models import (  # noqa: E402,F401
    AlfaCRMImportJob,
    ExternalImportRecord,
)
from app.modules.lessons.models import Lesson  # noqa: E402,F401
from app.modules.passes.models import PassRecord  # noqa: E402,F401
from app.modules.teachers.models import Teacher, TeacherContact  # noqa: E402,F401
