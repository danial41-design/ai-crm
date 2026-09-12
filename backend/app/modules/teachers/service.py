from datetime import date, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, Select, String, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext, RecordScope
from app.models import (
    ExternalImportRecord,
    Lesson,
    OrganizationMembership,
    Teacher,
    TeacherContact,
)
from app.modules.teachers.schemas import TeacherCreate, TeacherUpdate
from app.shared.audit import add_audit

#: One page of teachers. The screen offers 20/50/100; anything larger is a report,
#: not a list, and would make the count query the cheap half of the request.
MAX_PAGE_SIZE = 100

#: How far ahead a teacher card looks for lessons.
UPCOMING_WINDOW = timedelta(days=30)

_SORTABLE = {
    "full_name": Teacher.full_name,
    "birth_date": Teacher.birth_date,
    "created_at": Teacher.created_at,
    "hired_at": Teacher.hired_at,
    "status": Teacher.status,
}


def serialize(teacher: Teacher) -> dict[str, Any]:
    return {
        "id": str(teacher.id),
        "full_name": teacher.full_name,
        "birth_date": teacher.birth_date.isoformat() if teacher.birth_date else None,
        "gender": teacher.gender,
        "qualification": teacher.qualification,
        "avatar_url": teacher.avatar_url,
        "hired_at": teacher.hired_at.isoformat() if teacher.hired_at else None,
        "note": teacher.note,
        "responsible_membership_id": (
            str(teacher.responsible_membership_id) if teacher.responsible_membership_id else None
        ),
        "status": teacher.status,
        "color": teacher.color,
        "branch_ids": list(teacher.branch_ids or []),
        "external_source": teacher.external_source,
        "external_id": teacher.external_id,
        "created_at": teacher.created_at.isoformat() if teacher.created_at else None,
        "updated_at": teacher.updated_at.isoformat() if teacher.updated_at else None,
        "contacts": [
            {"id": str(item.id), "kind": item.kind, "value": item.value, "note": item.note}
            for item in sorted(teacher.contacts, key=lambda item: item.position)
        ],
    }


def _branch_scope(actor: ActorContext) -> ColumnElement[bool]:
    """The teachers this member's branches let them see.

    ``Teacher.branch_ids`` is a JSON array, so this reuses the containment test
    the ``branch_id`` filter already uses: a string match on the rendered array,
    anchored by the quotes so "12" cannot match "120". A teacher who belongs to
    no branch belongs to the organization and stays visible to everyone.
    """
    if not actor.branch_ids:
        return true()
    rendered = func.cast(Teacher.branch_ids, String)
    return or_(
        rendered.in_(("[]", "null")),
        Teacher.branch_ids.is_(None),
        *(rendered.like(f'%"{branch_id}"%') for branch_id in sorted(actor.branch_ids)),
    )


def _scoped(actor: ActorContext) -> Select[tuple[Teacher]]:
    statement = select(Teacher).where(
        Teacher.organization_id == actor.organization_id, _branch_scope(actor)
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        # Same rule the rest of the CRM applies: an employee sees what is theirs.
        statement = statement.where(Teacher.responsible_membership_id == actor.membership_id)
    return statement


def _filtered(
    statement: Select[Any],
    *,
    query: str | None,
    status_value: str | None,
    branch_id: str | None,
    manager_id: UUID | None,
    gender: str | None,
    archived: bool | None,
    born_from: date | None,
    born_to: date | None,
    has_phone: bool | None,
) -> Select[Any]:
    if query:
        needle = f"%{query.strip()}%"
        # The contact match is a correlated EXISTS rather than a join so a teacher
        # with three matching numbers is still one row.
        statement = statement.where(
            or_(
                Teacher.full_name.ilike(needle),
                select(TeacherContact.id)
                .where(TeacherContact.teacher_id == Teacher.id, TeacherContact.value.ilike(needle))
                .exists(),
            )
        )
    if status_value:
        statement = statement.where(Teacher.status == status_value)
    if archived is not None:
        statement = (
            statement.where(Teacher.status == "ARCHIVED")
            if archived
            else statement.where(Teacher.status != "ARCHIVED")
        )
    if manager_id is not None:
        statement = statement.where(Teacher.responsible_membership_id == manager_id)
    if gender:
        statement = statement.where(Teacher.gender == gender)
    if born_from is not None:
        statement = statement.where(Teacher.birth_date >= born_from)
    if born_to is not None:
        statement = statement.where(Teacher.birth_date <= born_to)
    if has_phone:
        statement = statement.where(
            select(TeacherContact.id)
            .where(
                TeacherContact.teacher_id == Teacher.id,
                TeacherContact.kind.in_(["mobile", "whatsapp", "work"]),
            )
            .exists()
        )
    if branch_id:
        # `branch_ids` is a JSON array; a portable containment test across SQLite and
        # Postgres is a string match on the rendered array, anchored by the quotes so
        # "12" cannot match "120".
        statement = statement.where(
            func.cast(Teacher.branch_ids, String).like(f'%"{branch_id}"%')
        )
    return statement


async def list_teachers(
    session: AsyncSession,
    actor: ActorContext,
    *,
    query: str | None = None,
    page: int = 1,
    page_size: int = 20,
    sort: str = "full_name",
    order: str = "asc",
    status_value: str | None = None,
    branch_id: str | None = None,
    manager_id: UUID | None = None,
    gender: str | None = None,
    archived: bool | None = None,
    born_from: date | None = None,
    born_to: date | None = None,
    has_phone: bool | None = None,
) -> dict[str, Any]:
    """One page, plus the total the pager needs to know how many there are."""
    actor.require("teachers.read")
    size = max(1, min(int(page_size), MAX_PAGE_SIZE))
    number = max(1, int(page))
    filters = {
        "query": query,
        "status_value": status_value,
        "branch_id": branch_id,
        "manager_id": manager_id,
        "gender": gender,
        "archived": archived,
        "born_from": born_from,
        "born_to": born_to,
        "has_phone": has_phone,
    }

    total = int(
        await session.scalar(
            _filtered(
                select(func.count()).select_from(Teacher).where(
                    Teacher.organization_id == actor.organization_id,
                    _branch_scope(actor),
                    *(
                        [Teacher.responsible_membership_id == actor.membership_id]
                        if actor.record_scope == RecordScope.ASSIGNED
                        else []
                    ),
                ),
                **filters,  # type: ignore[arg-type]
            )
        )
        or 0
    )

    column = _SORTABLE.get(sort, Teacher.full_name)
    direction = column.desc() if order.lower() == "desc" else column.asc()
    rows = (
        await session.execute(
            _filtered(_scoped(actor), **filters)  # type: ignore[arg-type]
            # `Teacher.id` breaks ties so paging is stable: without it two teachers
            # with the same name can swap places between page 1 and page 2.
            .order_by(direction, Teacher.id)
            .offset((number - 1) * size)
            .limit(size)
        )
    ).scalars()

    return {
        "items": [serialize(item) for item in rows],
        "total": total,
        "page": number,
        "page_size": size,
    }


async def get_owned(session: AsyncSession, actor: ActorContext, teacher_id: UUID) -> Teacher:
    teacher = (
        await session.execute(_scoped(actor).where(Teacher.id == teacher_id))
    ).scalar_one_or_none()
    if teacher is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Педагог не найден")
    return teacher


async def upcoming_lessons(
    session: AsyncSession, actor: ActorContext, teacher: Teacher, *, limit: int = 20
) -> list[dict[str, Any]]:
    """The teacher's lessons from today onwards.

    Matched three ways because a lesson can arrive by three routes: a native link
    (`teacher_ids`), an import that knows the other CRM's id (`teacher_external_ids`)
    and an import that only ever had a name. Nothing is invented — a teacher with no
    lessons returns an empty list rather than a placeholder.
    """
    permitted = "*" in actor.permissions or "calendar.read" in actor.permissions
    if not permitted:
        return []
    today = date.today()
    conditions = [
        func.cast(Lesson.teacher_ids, String).like(f'%"{teacher.id}"%')
    ]
    if teacher.external_id:
        conditions.append(
            func.cast(Lesson.teacher_external_ids, String).like(
                f'%"{teacher.external_id}"%'
            )
        )
    conditions.append(
        func.cast(Lesson.teacher_names, String).like(
            f'%"{teacher.full_name}"%'
        )
    )
    rows = (
        await session.execute(
            select(Lesson)
            .where(
                Lesson.organization_id == actor.organization_id,
                Lesson.lesson_date >= today,
                Lesson.lesson_date <= today + UPCOMING_WINDOW,
                or_(*conditions),
            )
            .order_by(Lesson.lesson_date, Lesson.time_from)
            .limit(limit)
        )
    ).scalars()
    return [
        {
            "id": str(item.id),
            "name": item.name,
            "lesson_date": item.lesson_date.isoformat(),
            "time_from": item.time_from.strftime("%H:%M"),
            "time_to": item.time_to.strftime("%H:%M"),
            "status": item.status,
            "subject_name": item.subject_name,
            "room_name": item.room_name,
            "group_names": item.group_names or [],
            "customer_names": item.customer_names or [],
        }
        for item in rows
    ]


async def _validate(session: AsyncSession, actor: ActorContext, membership_id: UUID | None) -> None:
    """A teacher may only be assigned to a member of this organization."""
    if membership_id is None:
        return
    found = await session.scalar(
        select(OrganizationMembership.id).where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == actor.organization_id,
        )
    )
    if found is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid membership reference")


def _check_branches(actor: ActorContext, branch_ids: list[str] | None) -> None:
    """Refuse to file a teacher under a branch the member does not work in.

    Without this the write would succeed and the teacher would vanish from the
    author's own list on the next request, which reads as data loss rather than
    as the refusal it actually is.
    """
    if not actor.branch_ids or not branch_ids:
        return
    outside = {str(item) for item in branch_ids} - actor.branch_ids
    if outside:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Нет доступа к филиалам: {', '.join(sorted(outside))}",
        )


def _write_contacts(
    session: AsyncSession, teacher: Teacher, payload: list[Any], organization_id: UUID
) -> None:
    teacher.contacts.clear()
    for position, entry in enumerate(payload):
        teacher.contacts.append(
            TeacherContact(
                organization_id=organization_id,
                kind=entry.kind,
                value=entry.value,
                note=entry.note,
                position=position,
            )
        )


async def create_teacher(
    session: AsyncSession, actor: ActorContext, data: TeacherCreate
) -> dict[str, Any]:
    actor.require("teachers.create")
    await _validate(session, actor, data.responsible_membership_id)
    _check_branches(actor, data.branch_ids)
    payload = data.model_dump(exclude={"contacts"})
    teacher = Teacher(organization_id=actor.organization_id, **payload)
    _write_contacts(session, teacher, data.contacts, actor.organization_id)
    session.add(teacher)
    await session.flush()
    add_audit(
        session,
        actor,
        action="teacher.create",
        entity_type="teacher",
        entity_id=teacher.id,
        old_values=None,
        new_values=data.model_dump(mode="json"),
        reason="Created teacher",
    )
    await session.commit()
    await session.refresh(teacher)
    return serialize(teacher)


async def update_teacher(
    session: AsyncSession, actor: ActorContext, teacher_id: UUID, data: TeacherUpdate
) -> dict[str, Any]:
    actor.require("teachers.update")
    teacher = await get_owned(session, actor, teacher_id)
    changes = data.model_dump(exclude_unset=True)
    if "responsible_membership_id" in changes:
        await _validate(session, actor, changes["responsible_membership_id"])
    if "branch_ids" in changes:
        _check_branches(actor, changes["branch_ids"])
    old = serialize(teacher)
    contacts = changes.pop("contacts", None)
    for key, value in changes.items():
        setattr(teacher, key, value)
    if contacts is not None:
        _write_contacts(session, teacher, data.contacts or [], actor.organization_id)
    add_audit(
        session,
        actor,
        action="teacher.update",
        entity_type="teacher",
        entity_id=teacher.id,
        old_values=old,
        new_values=data.model_dump(mode="json", exclude_unset=True),
        reason="Updated teacher",
    )
    await session.commit()
    await session.refresh(teacher)
    return serialize(teacher)


async def delete_teacher(session: AsyncSession, actor: ActorContext, teacher_id: UUID) -> None:
    actor.require("teachers.delete")
    teacher = await get_owned(session, actor, teacher_id)
    add_audit(
        session,
        actor,
        action="teacher.delete",
        entity_type="teacher",
        entity_id=teacher.id,
        old_values=serialize(teacher),
        new_values=None,
        reason="Deleted teacher",
    )
    await session.delete(teacher)
    await session.commit()


async def list_branches(session: AsyncSession, actor: ActorContext) -> list[dict[str, Any]]:
    """Branch options, read from what the organization actually has.

    Branches live in this system only as imported records — there is no local
    branch table to invent one in. An organization that has never run an import
    gets an empty list, and the form says so rather than offering a made-up name.
    """
    actor.require("teachers.read")
    rows = (
        await session.execute(
            select(ExternalImportRecord)
            .where(
                ExternalImportRecord.organization_id == actor.organization_id,
                ExternalImportRecord.entity_type == "branch",
            )
            .order_by(ExternalImportRecord.external_id)
        )
    ).scalars()
    branches: list[dict[str, Any]] = []
    for row in rows:
        source = (row.data or {}).get("source", {}) or {}
        branches.append(
            {
                "id": row.external_id,
                "name": str(source.get("name") or f"Филиал {row.external_id}"),
                "provider": row.provider,
            }
        )
    return branches
