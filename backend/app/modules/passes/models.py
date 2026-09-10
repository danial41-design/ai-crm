from datetime import date
from decimal import Decimal

from sqlalchemy import JSON, Date, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantMixin, TimestampMixin, UUIDPKMixin


class PassRecord(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """An IFlowCRM-owned subscription or tariff imported once from AlfaCRM."""

    __tablename__ = "pass_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source", "kind", "branch_external_id", "external_id",
            name="uq_pass_record_import_identity",
        ),
        Index("ix_pass_records_org_kind_dates", "organization_id", "kind", "end_date"),
        Index("ix_pass_records_org_branch", "organization_id", "branch_external_id"),
    )

    # SUBSCRIPTION | TARIFF
    kind: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(32), default="IFLOW")
    external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    branch_external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    name: Mapped[str] = mapped_column(String(240))
    customer_external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    customer_name: Mapped[str | None] = mapped_column(String(240), default=None)
    tariff_external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    start_date: Mapped[date | None] = mapped_column(Date, default=None)
    end_date: Mapped[date | None] = mapped_column(Date, default=None)
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), default=None)
    lesson_limit: Mapped[int | None] = mapped_column(Integer, default=None)
    lessons_used: Mapped[int] = mapped_column(Integer, default=0)
    balance: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), default=None)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE")
    note: Mapped[str | None] = mapped_column(Text, default=None)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
