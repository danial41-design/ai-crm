from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantMixin, TimestampMixin, UUIDPKMixin


class VoiceTestCall(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """A browser voice rehearsal and the exact tenant-scoped prompt it used.

    The Realtime client secret and microphone audio intentionally never enter this
    table.  A transcript is enough to review a rehearsal and is substantially
    safer to retain than raw voice data.
    """

    __tablename__ = "voice_test_calls"
    __table_args__ = (Index("ix_voice_test_calls_org_created", "organization_id", "created_at"),)

    started_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), default=None
    )
    status: Mapped[str] = mapped_column(String(20), default="STARTED")
    model: Mapped[str] = mapped_column(String(120))
    pipeline_name: Mapped[str] = mapped_column(String(200))
    stage_name: Mapped[str] = mapped_column(String(200))
    lead_name: Mapped[str | None] = mapped_column(String(120), default=None)
    scenario: Mapped[str | None] = mapped_column(Text, default=None)
    prompt: Mapped[str] = mapped_column(Text)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    failure_reason: Mapped[str | None] = mapped_column(Text, default=None)


class VoiceTestCallEvent(Base, UUIDPKMixin, TenantMixin):
    """An immutable text-only event from a voice rehearsal."""

    __tablename__ = "voice_test_call_events"
    __table_args__ = (
        Index("ix_voice_test_call_events_call_created", "call_id", "created_at"),
        Index("ix_voice_test_call_events_org_created", "organization_id", "created_at"),
    )

    call_id: Mapped[UUID] = mapped_column(ForeignKey("voice_test_calls.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
