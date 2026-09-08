from datetime import date, time
from typing import Any

from sqlalchemy import JSON, Date, Index, String, Text, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantMixin, TimestampMixin, UUIDPKMixin


class Lesson(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """A tenant-owned lesson, whether created locally or imported from another CRM."""

    __tablename__ = "lessons"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "external_source",
            "branch_external_id",
            "external_id",
            name="uq_lessons_external_identity",
        ),
        Index("ix_lessons_tenant_date", "organization_id", "lesson_date", "time_from"),
    )
    name: Mapped[str] = mapped_column(String(240))
    topic: Mapped[str | None] = mapped_column(String(500))
    lesson_date: Mapped[date] = mapped_column(Date)
    time_from: Mapped[time] = mapped_column(Time)
    time_to: Mapped[time] = mapped_column(Time)
    status: Mapped[str] = mapped_column(String(80), default="PLANNED")
    subject_name: Mapped[str | None] = mapped_column(String(240))
    room_name: Mapped[str | None] = mapped_column(String(240))
    teacher_names: Mapped[list[str]] = mapped_column(JSON, default=list)
    #: Native ``teachers.id`` values, as strings to match the other id lists here.
    #: ``teacher_names`` stays the display copy an import fills in; this is the link
    #: that survives a teacher being renamed, and is what the teacher card reads.
    teacher_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    group_names: Mapped[list[str]] = mapped_column(JSON, default=list)
    customer_names: Mapped[list[str]] = mapped_column(JSON, default=list)
    teacher_external_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    group_external_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    customer_external_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    note: Mapped[str | None] = mapped_column(Text)
    external_source: Mapped[str | None] = mapped_column(String(64))
    external_id: Mapped[str | None] = mapped_column(String(120))
    branch_external_id: Mapped[str | None] = mapped_column(String(120))
    raw_data: Mapped[dict[str, Any]] = mapped_column(default=dict)
