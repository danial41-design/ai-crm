from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.deps import ActorDep, SessionDep
from app.modules.access.catalog import catalog
from app.modules.access.schemas import (
    PasswordReset,
    RoleCreate,
    RoleUpdate,
    UserCreate,
    UserUpdate,
)
from app.modules.access.service import (
    copy_role,
    create_role,
    create_user,
    delete_role,
    delete_user,
    list_roles,
    list_users,
    reset_password,
    update_role,
    update_user,
)

router = APIRouter(prefix="/access", tags=["access"])


@router.get("/permissions")
async def permissions_route(actor: ActorDep) -> dict[str, Any]:
    """The catalogue the role editor is built from.

    Readable by anyone who may see roles: the tree is a description of the
    product's own capabilities, not of anyone's data.
    """
    actor.require("roles.read")
    return catalog()


# --- users -------------------------------------------------------------------


@router.get("/users")
async def list_users_route(
    actor: ActorDep,
    session: SessionDep,
    search: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    role: str | None = None,
    branch_id: str | None = None,
) -> dict[str, Any]:
    return await list_users(
        session,
        actor,
        query=search,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        role_key=role,
        branch_id=branch_id,
    )


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user_route(
    data: UserCreate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await create_user(session, actor, data)


@router.patch("/users/{membership_id}")
async def update_user_route(
    membership_id: UUID, data: UserUpdate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await update_user(session, actor, membership_id, data)


@router.post("/users/{membership_id}/password")
async def reset_password_route(
    membership_id: UUID, data: PasswordReset, actor: ActorDep, session: SessionDep
) -> dict[str, str]:
    return await reset_password(session, actor, membership_id, data.password)


@router.delete("/users/{membership_id}")
async def delete_user_route(
    membership_id: UUID, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await delete_user(session, actor, membership_id)


# --- roles -------------------------------------------------------------------


@router.get("/roles")
async def list_roles_route(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    return await list_roles(session, actor)


@router.post("/roles", status_code=status.HTTP_201_CREATED)
async def create_role_route(
    data: RoleCreate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await create_role(session, actor, data)


@router.patch("/roles/{role_id}")
async def update_role_route(
    role_id: UUID, data: RoleUpdate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await update_role(session, actor, role_id, data)


@router.post("/roles/{role_id}/copy", status_code=status.HTTP_201_CREATED)
async def copy_role_route(role_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    return await copy_role(session, actor, role_id)


@router.delete("/roles/{role_id}")
async def delete_role_route(
    role_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    reassign_to: UUID | None = Query(
        default=None,
        description="Роль, которую получат сотрудники удаляемой роли. "
        "Обязательна, если роль кому-то назначена.",
    ),
) -> dict[str, Any]:
    return await delete_role(session, actor, role_id, reassign_to)
