from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body
from pydantic import BaseModel

from app.api.deps import ActorDep, SessionDep
from app.modules.entities.schemas import (
    AutomationPayload,
    CompanyPayload,
    ContactPayload,
    CustomFieldPayload,
    DealPayload,
    EntityPatch,
    EventPayload,
    ServicePayload,
    TaskPayload,
)
from app.modules.entities.service import (
    create_entity,
    delete_entity,
    get_entity,
    list_entities,
    serialize,
    update_entity,
)

router = APIRouter(tags=["crm"])


def install_entity_routes(kind: str, payload_model: type[BaseModel]) -> None:
    async def list_route(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
        return await list_entities(session, actor, kind)

    async def get_route(entity_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
        return serialize(await get_entity(session, actor, kind, entity_id))

    async def create_route(
        actor: ActorDep,
        session: SessionDep,
        payload: Annotated[dict[str, Any], Body()],
    ) -> dict[str, Any]:
        data = payload_model.model_validate(payload)
        return await create_entity(session, actor, kind, data)

    async def patch_route(
        entity_id: UUID, patch: EntityPatch, actor: ActorDep, session: SessionDep
    ) -> dict[str, Any]:
        return await update_entity(
            session,
            actor,
            kind,
            entity_id,
            patch.values,
            patch.reason,
            expected_version=patch.expected_version,
        )

    async def delete_route(
        entity_id: UUID,
        actor: ActorDep,
        session: SessionDep,
        reason: Annotated[str, Body(embed=True)],
    ) -> dict[str, Any]:
        return await delete_entity(session, actor, kind, entity_id, reason)

    router.add_api_route(f"/{kind}", list_route, methods=["GET"], name=f"list_{kind}")
    router.add_api_route(f"/{kind}/{{entity_id}}", get_route, methods=["GET"], name=f"get_{kind}")
    router.add_api_route(
        f"/{kind}", create_route, methods=["POST"], status_code=201, name=f"create_{kind}"
    )
    router.add_api_route(
        f"/{kind}/{{entity_id}}", patch_route, methods=["PATCH"], name=f"update_{kind}"
    )
    router.add_api_route(
        f"/{kind}/{{entity_id}}", delete_route, methods=["DELETE"], name=f"delete_{kind}"
    )


_ENTITY_PAYLOADS: dict[str, type[BaseModel]] = {
    "contacts": ContactPayload,
    "companies": CompanyPayload,
    "deals": DealPayload,
    "services": ServicePayload,
    "tasks": TaskPayload,
    "events": EventPayload,
    "custom-fields": CustomFieldPayload,
    "automations": AutomationPayload,
}

for _kind, _model in _ENTITY_PAYLOADS.items():
    install_entity_routes(_kind, _model)
