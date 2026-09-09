from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.deps import ActorDep, SessionDep
from app.modules.teachers.schemas import TeacherCreate, TeacherUpdate
from app.modules.teachers.service import (
    create_teacher,
    delete_teacher,
    get_owned,
    list_branches,
    list_teachers,
    serialize,
    upcoming_lessons,
    update_teacher,
)

router = APIRouter(prefix="/teachers", tags=["teachers"])


@router.get("")
async def list_route(
    actor: ActorDep,
    session: SessionDep,
    search: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort: str = Query(default="full_name"),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
    status_filter: str | None = Query(default=None, alias="status"),
    branch_id: str | None = None,
    manager_id: UUID | None = None,
    gender: str | None = None,
    archived: bool | None = None,
    born_from: date | None = None,
    born_to: date | None = None,
    has_phone: bool | None = None,
) -> dict[str, Any]:
    """A page of teachers. Paging, filtering and sorting all happen in SQL, so the
    browser never holds the whole roster."""
    return await list_teachers(
        session,
        actor,
        query=search,
        page=page,
        page_size=page_size,
        sort=sort,
        order=order,
        status_value=status_filter,
        branch_id=branch_id,
        manager_id=manager_id,
        gender=gender,
        archived=archived,
        born_from=born_from,
        born_to=born_to,
        has_phone=has_phone,
    )


@router.get("/branches")
async def branches_route(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    """Declared before `/{teacher_id}` so "branches" is not read as an id."""
    return await list_branches(session, actor)


@router.get("/{teacher_id}")
async def get_route(teacher_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    teacher = await get_owned(session, actor, teacher_id)
    return {
        **serialize(teacher),
        "upcoming_lessons": await upcoming_lessons(session, actor, teacher),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_route(
    data: TeacherCreate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await create_teacher(session, actor, data)


@router.patch("/{teacher_id}")
async def update_route(
    teacher_id: UUID, data: TeacherUpdate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await update_teacher(session, actor, teacher_id, data)


@router.delete("/{teacher_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route(teacher_id: UUID, actor: ActorDep, session: SessionDep) -> None:
    await delete_teacher(session, actor, teacher_id)
