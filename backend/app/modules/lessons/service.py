from datetime import date
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Lesson
from app.modules.lessons.schemas import LessonCreate, LessonUpdate
from app.shared.audit import add_audit


def serialize(item: Lesson) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "name": item.name,
        "topic": item.topic,
        "lesson_date": item.lesson_date.isoformat(),
        "time_from": item.time_from.strftime("%H:%M"),
        "time_to": item.time_to.strftime("%H:%M"),
        "status": item.status,
        "subject_name": item.subject_name,
        "room_name": item.room_name,
        "teacher_names": item.teacher_names or [],
        "teacher_ids": [str(value) for value in (item.teacher_ids or [])],
        # AlfaCRM may have several teachers with the same visible name.  Keep
        # its native id in the API response so the timetable can keep them in
        # separate lanes instead of stacking their lessons on one another.
        "teacher_external_ids": item.teacher_external_ids or [],
        "group_names": item.group_names or [],
        "customer_names": item.customer_names or [],
        "note": item.note,
        "external_source": item.external_source,
        "external_id": item.external_id,
        "branch_external_id": item.branch_external_id,
    }


async def list_lessons(
    session: AsyncSession,
    actor: ActorContext,
    date_from: date,
    date_to: date,
    *,
    branch_id: str | None = None,
) -> list[dict[str, Any]]:
    actor.require("calendar.read")
    if (date_to - date_from).days > 93:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Период не может быть больше 93 дней"
        )
    conditions = [
        Lesson.organization_id == actor.organization_id,
        Lesson.lesson_date >= date_from,
        Lesson.lesson_date <= date_to,
    ]
    if branch_id:
        conditions.append(Lesson.branch_external_id == branch_id)
    rows = (
        await session.execute(
            select(Lesson)
            .where(*conditions)
            .order_by(Lesson.lesson_date, Lesson.time_from, Lesson.name)
        )
    ).scalars()
    return [serialize(item) for item in rows]


async def _owned(session: AsyncSession, actor: ActorContext, lesson_id: UUID) -> Lesson:
    item = await session.scalar(
        select(Lesson).where(
            Lesson.id == lesson_id, Lesson.organization_id == actor.organization_id
        )
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Урок не найден")
    return item


async def create_lesson(
    session: AsyncSession, actor: ActorContext, data: LessonCreate
) -> dict[str, Any]:
    actor.require("calendar.create")
    item = Lesson(organization_id=actor.organization_id, **data.model_dump())
    session.add(item)
    await session.flush()
    add_audit(
        session,
        actor,
        action="lesson.create",
        entity_type="lesson",
        entity_id=item.id,
        old_values=None,
        new_values=data.model_dump(mode="json"),
        reason="Created lesson",
    )
    await session.commit()
    await session.refresh(item)
    return serialize(item)


async def update_lesson(
    session: AsyncSession, actor: ActorContext, lesson_id: UUID, data: LessonUpdate
) -> dict[str, Any]:
    actor.require("calendar.update")
    item = await _owned(session, actor, lesson_id)
    changes = data.model_dump(exclude_unset=True)
    start = changes.get("time_from", item.time_from)
    end = changes.get("time_to", item.time_to)
    if end <= start:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Время окончания должно быть позже начала"
        )
    old = serialize(item)
    for key, value in changes.items():
        setattr(item, key, value)
    add_audit(
        session,
        actor,
        action="lesson.update",
        entity_type="lesson",
        entity_id=item.id,
        old_values=old,
        new_values=data.model_dump(mode="json", exclude_unset=True),
        reason="Updated lesson",
    )
    await session.commit()
    await session.refresh(item)
    return serialize(item)


async def delete_lesson(session: AsyncSession, actor: ActorContext, lesson_id: UUID) -> None:
    actor.require("calendar.delete")
    item = await _owned(session, actor, lesson_id)
    add_audit(
        session,
        actor,
        action="lesson.delete",
        entity_type="lesson",
        entity_id=item.id,
        old_values=serialize(item),
        new_values=None,
        reason="Deleted lesson",
    )
    await session.delete(item)
    await session.commit()
