from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy import Date, DateTime, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext, RecordScope
from app.models import (
    Automation,
    Company,
    Contact,
    CustomField,
    Deal,
    Event,
    Lead,
    MembershipStatus,
    OrganizationMembership,
    Pipeline,
    PipelineStage,
    Service,
    Task,
)
from app.modules.entities.custom_fields import validate_custom_data
from app.modules.outbox.service import emit
from app.shared.audit import add_audit

#: Kind -> the singular aggregate name used in domain event types.
EVENT_AGGREGATE = {
    "contacts": "contact",
    "companies": "company",
    "deals": "deal",
    "services": "service",
    "tasks": "task",
    "events": "event",
    "custom-fields": "custom_field",
    "automations": "automation",
}

ENTITY_MAP: dict[str, tuple[Any, str]] = {
    "contacts": (Contact, "contacts"),
    "companies": (Company, "companies"),
    "deals": (Deal, "deals"),
    "services": (Service, "services"),
    "tasks": (Task, "tasks"),
    "events": (Event, "calendar"),
    "custom-fields": (CustomField, "custom_fields"),
    "automations": (Automation, "automations"),
}

ALLOWED_UPDATE_FIELDS = {
    "contacts": {
        "first_name",
        "last_name",
        "email",
        "phone",
        "whatsapp",
        "telegram",
        "instagram",
        "birth_date",
        "gender",
        "company_id",
        "responsible_membership_id",
        "custom_data",
    },
    "companies": {
        "name",
        "website",
        "phone",
        "email",
        "responsible_membership_id",
        "custom_data",
    },
    "deals": {"title", "status", "amount", "currency", "responsible_membership_id", "custom_data"},
    "services": {"name", "description", "price", "currency", "active", "custom_data"},
    "tasks": {"title", "description", "status", "priority", "due_at", "assignee_membership_id"},
    "events": {"title", "starts_at", "ends_at", "timezone", "location"},
    "custom-fields": {"name", "required", "config", "active"},
    "automations": {"name", "status", "trigger", "conditions", "delay", "actions"},
}

RESPONSIBLE_FIELDS = {
    "contacts": "responsible_membership_id",
    "companies": "responsible_membership_id",
    "deals": "responsible_membership_id",
}

CUSTOM_ENTITY_TYPES = {
    "contacts": "contact",
    "companies": "company",
    "deals": "deal",
}

NON_NULL_UPDATE_FIELDS = {
    "contacts": {"first_name", "custom_data"},
    "companies": {"name", "custom_data"},
    "deals": {"title", "status", "custom_data"},
}


async def _require_tenant_reference(
    session: AsyncSession,
    actor: ActorContext,
    model: Any,
    entity_id: UUID | None,
    label: str,
    *,
    active_membership: bool = False,
) -> None:
    if entity_id is None:
        return
    predicates = [model.id == entity_id, model.organization_id == actor.tenant.organization_id]
    if active_membership:
        predicates.append(model.status == MembershipStatus.ACTIVE)
    exists = (await session.execute(select(model.id).where(*predicates))).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid {label} reference")


async def _validate_crm_payload(
    session: AsyncSession,
    actor: ActorContext,
    kind: str,
    payload: dict[str, Any],
    *,
    creating: bool,
) -> None:
    uuid_fields = {
        "contacts": {"company_id", "responsible_membership_id"},
        "companies": {"responsible_membership_id"},
        "deals": {
            "lead_id",
            "contact_id",
            "company_id",
            "pipeline_id",
            "stage_id",
            "responsible_membership_id",
        },
    }.get(kind, set())
    for field in uuid_fields & payload.keys():
        if payload[field] is not None and not isinstance(payload[field], UUID):
            try:
                payload[field] = UUID(str(payload[field]))
            except ValueError as exc:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid UUID for {field}"
                ) from exc

    responsible_field = RESPONSIBLE_FIELDS.get(kind)
    if responsible_field:
        responsible_id = payload.get(responsible_field)
        if creating and actor.record_scope == RecordScope.ASSIGNED and responsible_id is None:
            responsible_id = actor.membership_id
            payload[responsible_field] = responsible_id
        if (
            responsible_id is not None
            and actor.record_scope == RecordScope.ASSIGNED
            and responsible_id != actor.membership_id
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Record assignment is outside scope")
        await _require_tenant_reference(
            session,
            actor,
            OrganizationMembership,
            responsible_id,
            "responsible membership",
            active_membership=True,
        )

    if kind == "contacts" and "company_id" in payload:
        await _require_tenant_reference(
            session, actor, Company, payload.get("company_id"), "company"
        )
    if kind == "deals":
        for field, model, label in (
            ("lead_id", Lead, "lead"),
            ("contact_id", Contact, "contact"),
            ("company_id", Company, "company"),
        ):
            if field in payload:
                await _require_tenant_reference(session, actor, model, payload.get(field), label)
        pipeline_id = payload.get("pipeline_id")
        stage_id = payload.get("stage_id")
        if (pipeline_id is None) != (stage_id is None):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Deal pipeline and stage must be provided together",
            )
        if pipeline_id is not None:
            pipeline = (
                await session.execute(
                    select(Pipeline).where(
                        Pipeline.id == pipeline_id,
                        Pipeline.organization_id == actor.tenant.organization_id,
                        Pipeline.entity_type == "deal",
                    )
                )
            ).scalar_one_or_none()
            stage = (
                await session.execute(
                    select(PipelineStage).where(
                        PipelineStage.id == stage_id,
                        PipelineStage.organization_id == actor.tenant.organization_id,
                        PipelineStage.pipeline_id == pipeline_id,
                    )
                )
            ).scalar_one_or_none()
            if pipeline is None or stage is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid deal pipeline or stage"
                )

    if kind in {"contacts", "companies", "deals"} and "custom_data" in payload:
        await validate_custom_data(
            session, actor.tenant, CUSTOM_ENTITY_TYPES[kind], payload["custom_data"]
        )


def _coerce_temporal(row: Any, values: dict[str, Any]) -> None:
    """Turn ISO strings into the date/datetime objects their columns expect.

    ``EntityPatch.values`` is ``dict[str, Any]``, so a PATCH body reaches this
    layer as raw JSON with no model to coerce it: a date arrives as ``str`` and
    is handed straight to ``setattr``. The driver then rejects it at flush time
    and the caller gets a 500 for what is really a well-formed request. Parsing
    here keeps the failure a 422 with a message that names the field.
    """
    for key, value in list(values.items()):
        if not isinstance(value, str):
            continue
        column = row.__table__.columns.get(key)
        if column is None:
            continue
        is_date = isinstance(column.type, Date) and not isinstance(column.type, DateTime)
        if not is_date and not isinstance(column.type, DateTime):
            continue
        try:
            values[key] = date.fromisoformat(value) if is_date else datetime.fromisoformat(value)
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid date value for {key}"
            ) from exc


def serialize(item: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for column in item.__table__.columns:
        value = getattr(item, column.name)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        elif isinstance(value, UUID):
            value = str(value)
        result[column.name] = value
    return result


def entity_event_payload(kind: str, row: Any) -> dict[str, Any]:
    """Tenant-safe event body: the serialized row plus the aggregate name."""
    return {
        **serialize(row),
        "entity_type": EVENT_AGGREGATE[kind],
        "id": str(row.id),
    }


async def list_entities(
    session: AsyncSession,
    actor: ActorContext,
    kind: str,
    query: str | None = None,
) -> list[dict[str, Any]]:
    model, permission_group = ENTITY_MAP[kind]
    actor.require(f"{permission_group}.read")
    stmt = select(model).where(model.organization_id == actor.tenant.organization_id)
    responsible_field = RESPONSIBLE_FIELDS.get(kind)
    if actor.record_scope == RecordScope.ASSIGNED and responsible_field:
        stmt = stmt.where(getattr(model, responsible_field) == actor.membership_id)
    search_fields = {
        "contacts": ("first_name", "last_name", "email", "phone"),
        "companies": ("name", "email", "phone", "website"),
        "deals": ("title", "status"),
    }.get(kind, ())
    if query and search_fields:
        stmt = stmt.where(
            or_(*(getattr(model, field).ilike(f"%{query}%") for field in search_fields))
        )
    # The leads screen renders a contact alongside every lead.  Keeping only
    # the first 200 contacts meant an imported organization with, say, 589
    # leads showed «Нет контактов» for everyone after that arbitrary cut-off,
    # even though `lead.contact_id` and the phone were valid.  The lead board
    # itself supports 2,000 rows, so its supporting contact projection must
    # cover the same bound.
    limit = 2_000 if kind == "contacts" else 200
    rows = (await session.execute(stmt.order_by(model.created_at.desc()).limit(limit))).scalars()
    return [serialize(row) for row in rows]


async def get_entity(
    session: AsyncSession, actor: ActorContext, kind: str, entity_id: UUID, action: str = "read"
) -> Any:
    model, permission_group = ENTITY_MAP[kind]
    actor.require(f"{permission_group}.{action}")
    stmt = select(model).where(
        model.id == entity_id, model.organization_id == actor.tenant.organization_id
    )
    responsible_field = RESPONSIBLE_FIELDS.get(kind)
    if actor.record_scope == RecordScope.ASSIGNED and responsible_field:
        stmt = stmt.where(getattr(model, responsible_field) == actor.membership_id)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entity not found")
    return row


async def create_entity(
    session: AsyncSession, actor: ActorContext, kind: str, data: BaseModel, source: str = "USER"
) -> dict[str, Any]:
    model, permission_group = ENTITY_MAP[kind]
    actor.require(f"{permission_group}.create")
    payload = data.model_dump()
    await _validate_crm_payload(session, actor, kind, payload, creating=True)
    row = model(organization_id=actor.organization_id, **payload)
    if kind == "automations":
        # An automation runs under the live authority of whoever configured it.
        row.created_by_membership_id = actor.membership_id
    session.add(row)
    await session.flush()
    add_audit(
        session,
        actor,
        action=f"{kind}.create",
        entity_type=kind,
        entity_id=row.id,
        old_values=None,
        new_values=jsonable_encoder(payload),
        reason=f"Created {kind}",
        source=source,
    )
    emit(
        session,
        actor,
        event_type=f"{EVENT_AGGREGATE[kind]}.created",
        aggregate_type=EVENT_AGGREGATE[kind],
        aggregate_id=row.id,
        payload=entity_event_payload(kind, row),
        source=source,
    )
    await session.commit()
    await session.refresh(row)
    return serialize(row)


async def update_entity(
    session: AsyncSession,
    actor: ActorContext,
    kind: str,
    entity_id: UUID,
    values: dict[str, Any],
    reason: str,
    source: str = "USER",
    expected_version: int | None = None,
) -> dict[str, Any]:
    row = await get_entity(session, actor, kind, entity_id, "update")
    if not values:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No update values supplied")
    forbidden = set(values) - ALLOWED_UPDATE_FIELDS[kind]
    if forbidden:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Fields not updateable: {sorted(forbidden)}"
        )
    null_fields = {
        field
        for field in NON_NULL_UPDATE_FIELDS.get(kind, set())
        if values.get(field) is None and field in values
    }
    if null_fields:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Fields cannot be null: {sorted(null_fields)}",
        )
    if expected_version is not None and hasattr(row, "version"):
        if row.version != expected_version:
            raise HTTPException(status.HTTP_409_CONFLICT, "Entity changed; refresh before updating")
    _coerce_temporal(row, values)
    await _validate_crm_payload(session, actor, kind, values, creating=False)
    old = {key: getattr(row, key) for key in values}
    for key, value in values.items():
        setattr(row, key, value)
    if hasattr(row, "version"):
        row.version += 1
    add_audit(
        session,
        actor,
        action=f"{kind}.update",
        entity_type=kind,
        entity_id=row.id,
        old_values=jsonable_encoder(old),
        new_values=jsonable_encoder(values),
        reason=reason,
        source=source,
    )
    emit(
        session,
        actor,
        event_type=f"{EVENT_AGGREGATE[kind]}.updated",
        aggregate_type=EVENT_AGGREGATE[kind],
        aggregate_id=row.id,
        payload={
            **entity_event_payload(kind, row),
            "changed_fields": sorted(values),
        },
        source=source,
    )
    await session.commit()
    await session.refresh(row)
    return serialize(row)


async def delete_entity(
    session: AsyncSession,
    actor: ActorContext,
    kind: str,
    entity_id: UUID,
    reason: str,
    source: str = "USER",
) -> dict[str, Any]:
    row = await get_entity(session, actor, kind, entity_id, "delete")
    old = serialize(row)
    add_audit(
        session,
        actor,
        action=f"{kind}.delete",
        entity_type=kind,
        entity_id=row.id,
        old_values=old,
        new_values=None,
        reason=reason,
        source=source,
    )
    await session.delete(row)
    await session.commit()
    return {"id": str(entity_id), "deleted": True}
