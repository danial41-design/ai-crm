from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, status

from app.api.deps import ActorDep, SessionDep
from app.modules.lessons.schemas import LessonCreate, LessonUpdate
from app.modules.lessons.service import create_lesson, delete_lesson, list_lessons, update_lesson

router = APIRouter(prefix="/lessons", tags=["lessons"])


@router.get("")
async def list_route(
    actor: ActorDep,
    session: SessionDep,
    date_from: date | None = None,
    date_to: date | None = None,
    branch_id: str | None = None,
):
    start = date_from or date.today() - timedelta(days=7)
    end = date_to or date.today() + timedelta(days=30)
    return await list_lessons(session, actor, start, end, branch_id=branch_id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_route(data: LessonCreate, actor: ActorDep, session: SessionDep):
    return await create_lesson(session, actor, data)


@router.patch("/{lesson_id}")
async def update_route(lesson_id: UUID, data: LessonUpdate, actor: ActorDep, session: SessionDep):
    return await update_lesson(session, actor, lesson_id, data)


@router.delete("/{lesson_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route(lesson_id: UUID, actor: ActorDep, session: SessionDep) -> None:
    await delete_lesson(session, actor, lesson_id)
