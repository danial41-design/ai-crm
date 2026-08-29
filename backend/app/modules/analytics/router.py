from typing import Any

from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.modules.analytics.service import get_analytics

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("")
async def analytics_route(
    actor: ActorDep, session: SessionDep, days: int = Query(default=30, ge=1, le=366)
) -> dict[str, Any]:
    return await get_analytics(session, actor, days)
