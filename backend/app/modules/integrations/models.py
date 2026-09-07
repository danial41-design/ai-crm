from typing import Any

from sqlalchemy import Index, String, UniqueConstraint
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
