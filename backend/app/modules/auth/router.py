from fastapi import APIRouter

from app.api.deps import ActorDep, SessionDep
from app.models import OrganizationMembership
from app.modules.access.catalog import allowed_menu
from app.modules.auth.schemas import (
    LoginRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from app.modules.auth.service import login, refresh, register

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register_route(data: RegisterRequest, session: SessionDep) -> TokenResponse:
    return await register(session, data)


@router.post("/login", response_model=TokenResponse)
async def login_route(data: LoginRequest, session: SessionDep) -> TokenResponse:
    return await login(session, data)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_route(data: RefreshRequest, session: SessionDep) -> TokenResponse:
    return await refresh(session, data)


@router.get("/me", response_model=MeResponse)
async def me(actor: ActorDep, session: SessionDep) -> MeResponse:
    """Who is signed in, what they may do, and which sections they may open."""
    membership = await session.get(OrganizationMembership, actor.membership_id)
    # The narrowest choice across the member's roles wins: holding two roles must
    # not hand somebody a section neither of them was granted on its own.
    chosen: list[str] = []
    for role in membership.roles if membership else []:
        chosen.extend(role.menu_items or [])
    return MeResponse(
        user_id=actor.user_id,
        membership_id=actor.membership_id,
        organization_id=actor.organization_id,
        permissions=sorted(actor.permissions),
        roles=sorted(actor.role_keys),
        menu=allowed_menu(actor.permissions, chosen),
    )
