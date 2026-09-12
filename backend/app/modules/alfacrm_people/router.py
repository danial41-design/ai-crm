from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.modules.alfacrm_people.schemas import AlfaCustomerOut, AlfaLeadOut
from app.modules.alfacrm_people.service import list_customers, list_leads

router = APIRouter(prefix="/alfacrm", tags=["alfacrm"])


@router.get("/customers", response_model=list[AlfaCustomerOut])
async def customers_route(
    actor: ActorDep,
    session: SessionDep,
    branch_id: str | None = Query(default=None, max_length=120),
    q: str | None = Query(default=None, max_length=200),
) -> list[AlfaCustomerOut]:
    return await list_customers(session, actor, branch_id=branch_id, query=q)


@router.get("/leads", response_model=list[AlfaLeadOut])
async def leads_route(
    actor: ActorDep,
    session: SessionDep,
    branch_id: str | None = Query(default=None, max_length=120),
    q: str | None = Query(default=None, max_length=200),
) -> list[AlfaLeadOut]:
    return await list_leads(session, actor, branch_id=branch_id, query=q)
