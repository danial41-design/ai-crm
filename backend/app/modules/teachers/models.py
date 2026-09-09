from datetime import date
from uuid import UUID

from sqlalchemy import JSON, Date, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models import Base, TenantMixin, TimestampMixin, UUIDPKMixin


class Teacher(Base, UUIDPKMixin, TimestampMixin, TenantMixin):
    """A teacher the organization owns and edits.

    Deliberately separate from :class:`ExternalImportRecord`. An imported teacher is
    a lossless snapshot of another CRM's row, replaced wholesale on every sync — a
    colour, a responsible manager or a status written onto it would be silently
    discarded the next time the importer ran. ``external_id`` links the two instead,
    so an imported teacher can be adopted without either side owning the other's
    fields.
    """

    __tablename__ = "teachers"
    __table_args__ = (
        Index("ix_teachers_tenant_status", "organization_id", "status"),
        Index("ix_teachers_tenant_name", "organization_id", "full_name"),
    )

    full_name: Mapped[str] = mapped_column(String(240), index=True)
    birth_date: Mapped[date | None] = mapped_column(Date, index=True)
    #: Free-form for the same reason as ``contacts.gender``: the set of answers an
    #: organization needs is theirs, and a constraint here is a migration each time.
    gender: Mapped[str | None] = mapped_column(String(16))
    #: What the teacher is qualified to teach. AlfaCRM keeps this as a
    #: `teacher-to-skill` relation; there is no skills directory here, so it is
    #: stored as the organization's own wording rather than a foreign key to a
    #: table that does not exist.
    qualification: Mapped[str | None] = mapped_column(String(240))
    #: AlfaCRM's `avatar_url`. A URL rather than an upload: this product has no
    #: file storage, and inventing one to hold a photo is a larger decision than
    #: showing the picture the other CRM already hosts.
    avatar_url: Mapped[str | None] = mapped_column(String(1000))
    #: AlfaCRM's `e_date` — when the teacher joined.
    hired_at: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)
    responsible_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organization_memberships.id", ondelete="SET NULL"), index=True
    )
    #: ACTIVE | INACTIVE | ARCHIVED. Archiving is reversible and keeps the row.
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", server_default="ACTIVE")
    #: Hex, used to tell one teacher's lessons from another's in a schedule.
    color: Mapped[str | None] = mapped_column(String(9))
    #: External branch ids, matching how ``Lesson`` already stores its own external
    #: references. Branches exist in this system only as imported records, so there
    #: is no local table to point a foreign key at.
    branch_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    external_source: Mapped[str | None] = mapped_column(String(64))
    external_id: Mapped[str | None] = mapped_column(String(120), index=True)

    contacts: Mapped[list["TeacherContact"]] = relationship(
        back_populates="teacher",
        cascade="all, delete-orphan",
        order_by="TeacherContact.position",
        lazy="selectin",
    )


class TeacherContact(Base, UUIDPKMixin, TenantMixin):
    """One way to reach a teacher.

    A row per contact rather than a JSON blob on the teacher: the list is searchable
    by phone and email, which a JSON column cannot answer portably, and each entry
    carries its own note ("личный", "рабочий") that a fixed column set has nowhere
    to put.
    """

    __tablename__ = "teacher_contacts"
    __table_args__ = (Index("ix_teacher_contacts_tenant_value", "organization_id", "value"),)

    teacher_id: Mapped[UUID] = mapped_column(
        ForeignKey("teachers.id", ondelete="CASCADE"), index=True
    )
    #: mobile | whatsapp | work | email | telegram
    kind: Mapped[str] = mapped_column(String(24))
    value: Mapped[str] = mapped_column(String(320))
    note: Mapped[str | None] = mapped_column(String(160))
    position: Mapped[int] = mapped_column(default=0)

    teacher: Mapped[Teacher] = relationship(back_populates="contacts")
