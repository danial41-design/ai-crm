from datetime import date
from decimal import Decimal

from sqlalchemy import JSON, Date, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantMixin, TimestampMixin, UUIDPKMixin


class FinanceRecord(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """A financial operation or one of its directories, owned by IFlowCRM.

    ``payload`` deliberately keeps fields that differ between cash accounts,
    discounts and bonus snapshots. Core columns are indexed and usable in the
    list and analytics; the complete imported source remains available without
    turning the user interface into a JSON viewer.
    """

    __tablename__ = "finance_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "source",
            "kind",
            "branch_external_id",
            "external_id",
            name="uq_finance_record_import_identity",
        ),
        Index("ix_finance_records_org_kind_date", "organization_id", "kind", "occurred_on"),
        Index("ix_finance_records_org_branch", "organization_id", "branch_external_id"),
    )

    #: PAYMENT | ACCOUNT | PAYMENT_TYPE | ITEM | ITEM_CATEGORY | DISCOUNT | BONUS
    kind: Mapped[str] = mapped_column(String(32), index=True)
    #: IFLOW for locally created rows; ALFACRM for the imported starting copy.
    source: Mapped[str] = mapped_column(String(32), default="IFLOW")
    external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    branch_external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    name: Mapped[str] = mapped_column(String(240))
    occurred_on: Mapped[date | None] = mapped_column(Date, index=True, default=None)
    #: Positive income, negative expense. Directories and discounts may leave it null.
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), default=None)
    customer_external_id: Mapped[str | None] = mapped_column(String(120), default=None)
    customer_name: Mapped[str | None] = mapped_column(String(240), default=None)
    status: Mapped[str] = mapped_column(String(32), default="CONFIRMED")
    note: Mapped[str | None] = mapped_column(Text, default=None)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
