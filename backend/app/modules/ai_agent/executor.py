from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.modules.ai_agent.policies import evaluate_tool_policy
from app.modules.ai_agent.registry import REGISTRY, ToolDescriptor
from app.modules.analytics.service import get_analytics
from app.modules.deals.service import move_deal
from app.modules.entities.schemas import (
    AutomationPayload,
    CompanyPayload,
    ContactPayload,
    CustomFieldPayload,
    DealPayload,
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
from app.modules.hitl.service import (
    claim_pending_action,
    fail_pending_action,
    finish_pending_action,
    plan_pending_action,
)
from app.modules.leads.schemas import LeadCreate, LeadMove, LeadUpdate
from app.modules.leads.service import (
    AI_LEAD_QUERY_LIMIT,
    bulk_delete_leads,
    bulk_move_leads,
    bulk_update_leads,
    create_lead,
    delete_lead,
    get_lead,
    list_leads,
    move_lead,
    prioritize_lead_touch_by_query,
    swap_lead_touch_slots_by_query,
    update_lead,
)
from app.modules.memberships.service import (
    invite_membership,
    list_memberships,
    remove_membership,
    update_membership,
)
from app.modules.messages.schemas import MessageSend
from app.modules.messages.service import bulk_send_messages, list_messages, send_message
from app.modules.operator_intelligence.service import answer_crm_question, diagnose_autopilot
from app.modules.outreach.service import send_client_message
from app.modules.pipelines.schemas import PipelineCreate, StageCreate
from app.modules.pipelines.service import (
    create_pipeline,
    create_stage,
    delete_pipeline,
    delete_stage,
    get_pipeline,
    list_pipelines,
    update_pipeline,
    update_stage,
)
from app.modules.templates.service import create_template

ENTITY_KIND = {
    "contact": "contacts",
    "company": "companies",
    "deal": "deals",
    "service": "services",
    "task": "tasks",
    "event": "events",
    "automation": "automations",
    "custom_field": "custom-fields",
}
CREATE_MODELS: dict[str, type[BaseModel]] = {
    "contact": ContactPayload,
    "company": CompanyPayload,
    "deal": DealPayload,
    "service": ServicePayload,
    "task": TaskPayload,
    "event": EventPayload,
    "automation": AutomationPayload,
    "custom_field": CustomFieldPayload,
}


def describe_tool(tool: ToolDescriptor) -> dict[str, Any]:
    return {
        "key": tool.key,
        "version": tool.version,
        "description": tool.description,
        "input_schema": tool.input_model.model_json_schema(),
        "output_schema": tool.output_model.model_json_schema(),
        "required_permissions": sorted(tool.required_permissions),
        "risk_level": tool.risk_level.value,
        "confirmation_policy": tool.confirmation_policy.value,
        "tenant_scope": tool.tenant_scope.value,
        "audit_policy": tool.audit_policy.value,
        "idempotency_policy": tool.idempotency_policy.value,
        "timeout_policy": tool.timeout_policy,
        "retry_policy": tool.retry_policy.value,
        "service_handler": tool.service_handler,
    }


def _validate_arguments(descriptor: ToolDescriptor, arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        validated = descriptor.input_model.model_validate(arguments)
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"code": "VALIDATION_ERROR", "errors": exc.errors(include_url=False)},
        ) from exc
    return validated.model_dump(mode="json", exclude_unset=True)


def _validate_output(descriptor: ToolDescriptor, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        validated = descriptor.output_model.model_validate(payload)
    except ValidationError as exc:
        raise RuntimeError(f"Invalid output contract for {descriptor.key}") from exc
    return validated.model_dump(mode="json", exclude_none=True)


async def invoke_tool(
    session: AsyncSession,
    actor: ActorContext,
    tool_key: str,
    arguments: dict[str, Any],
    *,
    idempotency_key: str | None = None,
    expected_version: int | None = None,
    conversation_id: UUID | None = None,
) -> dict[str, Any]:
    """Plan a tool call: either execute a READ tool or return a confirmation request.

    Confirmation policy comes from the server registry only. Neither the LLM nor the
    client can downgrade it, and nothing is mutated while a preview is being built.
    """
    descriptor = REGISTRY.get(tool_key)
    if not descriptor:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tool is not registered")
    envelope_arguments = arguments.copy()
    if expected_version is not None:
        argument_version = envelope_arguments.get("expected_version")
        if argument_version is not None and argument_version != expected_version:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                {"code": "VALIDATION_ERROR", "message": "Conflicting expected_version"},
            )
        envelope_arguments["expected_version"] = expected_version
    normalized_arguments = _validate_arguments(descriptor, envelope_arguments)
    decision = evaluate_tool_policy(actor, descriptor)
    if decision.confirmation_required:
        pending = await plan_pending_action(
            session,
            actor,
            descriptor,
            normalized_arguments,
            idempotency_key=idempotency_key,
            conversation_id=conversation_id,
        )
        return _validate_output(
            descriptor,
            {
                "status": "confirmation_required",
                "pending_action_id": str(pending.id),
                "execution_id": str(pending.execution_id),
                "expected_version": pending.version,
                "risk_level": pending.risk_level.value,
                "affected_count": pending.affected_count,
                "warnings": list(pending.warnings or []),
                "preview": pending.preview,
                "expires_at": pending.expires_at.isoformat(),
            },
        )
    data = await execute_tool(session, actor, descriptor, normalized_arguments)
    return _validate_output(
        descriptor,
        {
            "status": "success",
            "data": data,
            "affected_count": len(data) if isinstance(data, list) else 1,
            "affected_entities": [],
            "warnings": [],
            "audit_ids": [],
            "execution_id": str(uuid4()),
        },
    )


async def confirm_and_execute(
    session: AsyncSession,
    actor: ActorContext,
    action_id: UUID,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """Claim a pending action and run it exactly once."""
    action = await claim_pending_action(session, actor, action_id, expected_version)
    descriptor = REGISTRY.get(action.tool_key)
    if not descriptor or descriptor.version != action.tool_version:
        await fail_pending_action(session, action.id, "Tool is no longer available")
        raise HTTPException(status.HTTP_409_CONFLICT, "Tool version is no longer available")
    evaluate_tool_policy(actor, descriptor)
    action_uuid, execution_id = action.id, action.execution_id
    try:
        normalized_arguments = _validate_arguments(descriptor, dict(action.command["arguments"]))
        data = await execute_tool(session, actor, descriptor, normalized_arguments)
    except Exception as exc:
        await session.rollback()
        await fail_pending_action(session, action_uuid, str(exc))
        raise
    payload = {
        "status": "success",
        "data": data,
        "affected_count": action.affected_count,
        "affected_entities": action.affected_entities,
        "warnings": list(action.warnings or []),
        "execution_id": str(execution_id),
        "pending_action_id": str(action_uuid),
    }
    validated_payload = _validate_output(descriptor, payload)
    await finish_pending_action(session, actor, action, validated_payload)
    return validated_payload


async def execute_tool(
    session: AsyncSession, actor: ActorContext, descriptor: ToolDescriptor, args: dict[str, Any]
) -> Any:
    """Dispatch a validated tool call to an application service.

    Actor and tenant context are server-owned. This adapter deliberately contains no
    ORM query or business mutation logic.
    """
    actor.require(descriptor.permission)
    key = descriptor.key

    if key == "diagnose_autopilot":
        return await diagnose_autopilot(session, actor, str(args["question"]), args.get("lead_id"))
    if key == "answer_crm_question":
        return await answer_crm_question(session, actor, str(args["question"]))

    if key == "search_leads":
        # A tool result is read back into the model's context, so it keeps the
        # narrower cap the board no longer needs.
        return [
            serialize(row)
            for row in await list_leads(
                session, actor, args.get("query"), limit=AI_LEAD_QUERY_LIMIT
            )
        ]
    if key == "get_lead":
        return serialize(await get_lead(session, actor, UUID(args["lead_id"])))
    if key == "get_pipelines":
        return [
            {**serialize(row), "stages": [serialize(stage) for stage in row.stages]}
            for row in await list_pipelines(session, actor)
        ]
    if key == "get_pipeline":
        row = await get_pipeline(session, actor, UUID(args["pipeline_id"]))
        return {**serialize(row), "stages": [serialize(stage) for stage in row.stages]}

    read_kinds = {
        "search_contacts": "contacts",
        "search_companies": "companies",
        "search_deals": "deals",
        "get_services": "services",
        "get_tasks": "tasks",
        "get_calendar": "events",
        "get_automations": "automations",
    }
    if key in read_kinds:
        return await list_entities(session, actor, read_kinds[key], args.get("query"))
    get_kinds = {"get_contact": "contacts", "get_deal": "deals"}
    if key in get_kinds:
        entity = key.removeprefix("get_")
        return serialize(
            await get_entity(session, actor, get_kinds[key], UUID(args[f"{entity}_id"]))
        )
    if key == "get_employees":
        return await list_memberships(session, actor)
    if key == "get_messages":
        return await list_messages(session, actor)
    if key == "get_analytics":
        return await get_analytics(session, actor, int(args.get("days", 30)))

    if key == "send_message":
        return await send_message(
            session,
            actor,
            MessageSend(contact_id=UUID(str(args["contact_id"])), body=str(args["body"])),
            "AI",
        )

    if key == "send_client_message":
        return await send_client_message(
            session,
            actor,
            contact_id=UUID(str(args["contact_id"])),
            body=str(args["body"]),
            attachment_ids=[UUID(str(value)) for value in args.get("attachment_ids", [])],
            source="AI",
        )

    if key == "create_pipeline":
        return serialize(
            await create_pipeline(session, actor, PipelineCreate.model_validate(args), "AI")
        )
    if key == "create_stage":
        values = args.copy()
        pipeline_id = UUID(str(values.pop("pipeline_id")))
        return serialize(
            await create_stage(
                session, actor, pipeline_id, StageCreate.model_validate(values), "AI"
            )
        )
    if key == "create_lead":
        return serialize(await create_lead(session, actor, LeadCreate.model_validate(args), "AI"))
    if key == "create_employee":
        return await invite_membership(
            session,
            actor,
            email=str(args["email"]),
            full_name=str(args["full_name"]),
            role_key=str(args["role_key"]),
            source="AI",
        )
    if key == "create_template":
        return await create_template(session, actor, args, "AI")
    if key.startswith("create_"):
        entity = key.removeprefix("create_")
        if entity in ENTITY_KIND and entity in CREATE_MODELS:
            return await create_entity(
                session,
                actor,
                ENTITY_KIND[entity],
                CREATE_MODELS[entity].model_validate(args),
                "AI",
            )

    if key == "update_lead":
        values = args.copy()
        lead_id = UUID(str(values.pop("lead_id")))
        return serialize(
            await update_lead(session, actor, lead_id, LeadUpdate.model_validate(values), "AI")
        )
    if key == "update_employee":
        return await update_membership(
            session,
            actor,
            UUID(str(args["membership_id"])),
            role_keys=args.get("role_keys"),
            membership_status=args.get("status"),
            reason=str(args["reason"]),
            source="AI",
        )
    if key == "update_pipeline":
        values = args.copy()
        pipeline_id = UUID(str(values.pop("pipeline_id")))
        reason = str(values.pop("reason"))
        values.pop("expected_version", None)
        return await update_pipeline(
            session, actor, pipeline_id, values=values, reason=reason, source="AI"
        )
    if key == "update_stage":
        values = args.copy()
        stage_id = UUID(str(values.pop("stage_id")))
        reason = str(values.pop("reason"))
        values.pop("expected_version", None)
        return await update_stage(
            session, actor, stage_id, values=values, reason=reason, source="AI"
        )
    if key.startswith("update_"):
        entity = key.removeprefix("update_")
        if entity in ENTITY_KIND:
            values = args.copy()
            entity_id = UUID(str(values.pop(f"{entity}_id")))
            reason = str(values.pop("reason"))
            expected_version = values.pop("expected_version", None)
            return await update_entity(
                session,
                actor,
                ENTITY_KIND[entity],
                entity_id,
                values,
                reason,
                "AI",
                expected_version,
            )

    if key == "move_lead":
        values = args.copy()
        lead_id = UUID(str(values.pop("lead_id")))
        lead, old_pipeline, old_stage, audit_id = await move_lead(
            session, actor, lead_id, LeadMove.model_validate(values), "AI"
        )
        return {
            "lead": serialize(lead),
            "old_pipeline_id": str(old_pipeline),
            "old_stage_id": str(old_stage),
            "audit_id": str(audit_id),
        }
    if key == "prioritize_lead_touch":
        return await prioritize_lead_touch_by_query(session, actor, str(args["query"]))
    if key == "swap_lead_touch_slots":
        return await swap_lead_touch_slots_by_query(
            session,
            actor,
            str(args["first_query"]),
            str(args["second_query"]),
        )
    if key == "move_deal":
        return await move_deal(
            session,
            actor,
            UUID(str(args["deal_id"])),
            target_pipeline_id=UUID(str(args["target_pipeline_id"])),
            target_stage_id=UUID(str(args["target_stage_id"])),
            reason=str(args["reason"]),
            expected_version=args.get("expected_version"),
            source="AI",
        )
    if key == "bulk_move_leads":
        return await bulk_move_leads(
            session,
            actor,
            [UUID(str(value)) for value in args["lead_ids"]],
            target_pipeline_id=UUID(str(args["target_pipeline_id"])),
            target_stage_id=UUID(str(args["target_stage_id"])),
            reason=str(args["reason"]),
            source="AI",
        )
    if key == "bulk_update_leads":
        return await bulk_update_leads(
            session,
            actor,
            [UUID(str(value)) for value in args["lead_ids"]],
            values=args["values"],
            reason=str(args["reason"]),
            source="AI",
        )
    if key == "bulk_delete_leads":
        return await bulk_delete_leads(
            session,
            actor,
            [UUID(str(value)) for value in args["lead_ids"]],
            reason=str(args["reason"]),
            source="AI",
        )
    if key == "bulk_send_messages":
        return await bulk_send_messages(session, actor, args)

    if key == "delete_lead":
        return await delete_lead(
            session,
            actor,
            UUID(str(args["lead_id"])),
            reason=str(args.get("reason") or "AI deleted lead"),
            source="AI",
        )
    if key == "delete_pipeline":
        return await delete_pipeline(
            session,
            actor,
            UUID(str(args["pipeline_id"])),
            reason=str(args.get("reason") or "AI deleted pipeline"),
            source="AI",
        )
    if key == "delete_stage":
        return await delete_stage(
            session,
            actor,
            UUID(str(args["stage_id"])),
            reason=str(args.get("reason") or "AI deleted stage"),
            source="AI",
        )
    if key == "delete_employee":
        return await remove_membership(
            session,
            actor,
            UUID(str(args["membership_id"])),
            reason=str(args.get("reason") or "AI removed employee"),
            source="AI",
        )
    if key.startswith("delete_"):
        entity = key.removeprefix("delete_")
        if entity in ENTITY_KIND:
            return await delete_entity(
                session,
                actor,
                ENTITY_KIND[entity],
                UUID(str(args[f"{entity}_id"])),
                str(args.get("reason") or f"AI deleted {entity}"),
                "AI",
            )

    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        f"Tool {key} requires a specialized handler",
    )
