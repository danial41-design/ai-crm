from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantMixin, TimestampMixin, UUIDPKMixin


class ExternalImportRecord(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """Lossless source snapshot for entities whose native module may ship later."""

    __tablename__ = "external_import_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "provider",
            "entity_type",
            "branch_external_id",
            "external_id",
            name="uq_external_import_record_identity",
        ),
        Index("ix_external_records_tenant_provider", "organization_id", "provider"),
    )
    provider: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(80))
    external_id: Mapped[str] = mapped_column(String(120))
    branch_external_id: Mapped[str] = mapped_column(String(120), default="")
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AlfaCRMImportJob(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """Durable state of one background AlfaCRM import.

    API credentials are deliberately absent: the transient key travels only in the
    broker message to the worker and is discarded as soon as the job finishes.
    """

    __tablename__ = "alfacrm_import_jobs"
    __table_args__ = (
        Index("ix_alfacrm_import_jobs_org_created", "organization_id", "created_at"),
        Index("ix_alfacrm_import_jobs_org_status", "organization_id", "status"),
    )

    requested_by_membership_id: Mapped[UUID] = mapped_column(index=True)
    hostname: Mapped[str] = mapped_column(String(253))
    email: Mapped[str] = mapped_column(String(320))
    branch_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    celery_task_id: Mapped[str | None] = mapped_column(String(120), default=None)
    status: Mapped[str] = mapped_column(String(24), default="QUEUED")
    progress_current: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    current_section: Mapped[str | None] = mapped_column(String(500), default=None)
    branches: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    counts: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)
    errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
