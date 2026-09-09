from typing import Any

from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.modules.analytics.service import (
    get_analytics,
    get_analytics_capabilities,
    get_kasator_analytics,
    get_sales_analytics,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("")
async def analytics_route(
    actor: ActorDep, session: SessionDep, days: int = Query(default=30, ge=1, le=366)
) -> dict[str, Any]:
    return await get_analytics(session, actor, days)


@router.get("/capabilities")
async def analytics_capabilities_route(actor: ActorDep, session: SessionDep) -> dict[str, bool]:
    return await get_analytics_capabilities(session, actor)


@router.get("/sales")
async def sales_analytics_route(
    actor: ActorDep, session: SessionDep, days: int = Query(default=30, ge=1, le=366)
) -> dict[str, Any]:
    return await get_sales_analytics(session, actor, days)


@router.get("/kasator")
async def kasator_analytics_route(
    actor: ActorDep, session: SessionDep, days: int = Query(default=30, ge=1, le=366)
) -> dict[str, Any]:
    return await get_kasator_analytics(session, actor, days)
