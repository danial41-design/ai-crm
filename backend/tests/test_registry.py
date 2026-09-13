from dataclasses import replace
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext, RecordScope
from app.models import RiskLevel
from app.modules.ai_agent.executor import invoke_tool
from app.modules.ai_agent.policies import AuditPolicy, IdempotencyPolicy, RetryPolicy, TenantScope
from app.modules.ai_agent.registry import (
    REGISTRY,
    REGISTRY_BY_VERSION,
    ConfirmationPolicy,
    validate_registry,
)


def test_required_tool_contract_is_complete() -> None:
    required = {
        "search_contacts",
        "get_contact",
        "search_companies",
        "search_leads",
        "get_lead",
        "search_deals",
        "get_deal",
        "get_pipelines",
        "get_pipeline",
        "get_services",
        "get_employees",
        "get_tasks",
        "get_calendar",
        "get_analytics",
        "get_automations",
        "get_messages",
        "create_contact",
        "create_company",
        "create_lead",
        "create_deal",
        "create_service",
        "create_task",
        "create_event",
        "create_pipeline",
        "create_stage",
        "create_automation",
        "create_template",
        "create_custom_field",
        "create_employee",
        "update_contact",
        "update_company",
        "update_lead",
        "update_deal",
        "update_service",
        "update_task",
        "update_event",
        "update_pipeline",
        "update_stage",
        "update_employee",
        "update_automation",
        "update_custom_field",
        "move_lead",
        "prioritize_lead_touch",
        "swap_lead_touch_slots",
        "move_deal",
        "delete_contact",
        "delete_company",
        "delete_lead",
        "delete_deal",
        "delete_service",
        "delete_task",
        "delete_stage",
        "delete_automation",
        "delete_custom_field",
        "delete_employee",
        "delete_pipeline",
        "bulk_move_leads",
        "bulk_update_leads",
        "bulk_delete_leads",
        "bulk_send_messages",
    }
    assert not required - set(REGISTRY)


def test_destructive_and_bulk_tools_always_require_confirmation() -> None:
    for tool in REGISTRY.values():
        if tool.risk in {RiskLevel.DESTRUCTIVE, RiskLevel.BULK}:
            assert tool.confirmation == ConfirmationPolicy.REQUIRED


def test_every_mutating_tool_requires_confirmation() -> None:
    for tool in REGISTRY.values():
        if tool.risk != RiskLevel.READ:
            assert tool.confirmation == ConfirmationPolicy.REQUIRED


def test_every_descriptor_has_the_complete_versioned_contract() -> None:
    for tool in REGISTRY.values():
        assert tool.version
        assert REGISTRY_BY_VERSION[(tool.key, tool.version)] is tool
        assert tool.input_model.model_json_schema()["additionalProperties"] is False
        assert tool.output_model.model_json_schema()["additionalProperties"] is False
        assert tool.required_permissions
        assert tool.tenant_scope == TenantScope.ACTOR_ORGANIZATION
        assert tool.audit_policy in {AuditPolicy.ACTIVITY_ONLY, AuditPolicy.MUTATION_ATOMIC}
        assert tool.idempotency_policy in {
            IdempotencyPolicy.NONE,
            IdempotencyPolicy.PENDING_ACTION,
        }
        assert tool.timeout_policy > 0
        assert tool.retry_policy in {RetryPolicy.SAFE_TRANSIENT, RetryPolicy.NEVER}
        assert ".service." in tool.service_handler


def test_unknown_or_server_context_arguments_are_rejected() -> None:
    schema = REGISTRY["search_leads"].input_model
    with pytest.raises(ValidationError):
        schema.model_validate({"query": "Acme", "organization_id": "forged"})
    with pytest.raises(ValidationError):
        schema.model_validate({"actor_id": "forged"})


def test_registry_validation_fails_closed() -> None:
    tool = REGISTRY["search_leads"]
    with pytest.raises(RuntimeError, match="Duplicate"):
        validate_registry([tool, tool])
    with pytest.raises(RuntimeError, match="permission"):
        validate_registry([replace(tool, required_permissions=frozenset({"unknown.grant"}))])
    with pytest.raises(RuntimeError, match="schema"):
        validate_registry([replace(tool, input_model=cast(Any, object))])
    with pytest.raises(RuntimeError, match="handler"):
        validate_registry([replace(tool, service_handler="")])
    with pytest.raises(RuntimeError, match="handler"):
        validate_registry([replace(tool, service_handler="missing.service.call")])
    with pytest.raises(RuntimeError, match="Unsafe READ"):
        validate_registry([replace(tool, confirmation_policy=ConfirmationPolicy.REQUIRED)])


@pytest.mark.asyncio
async def test_policy_gate_blocks_before_service_execution() -> None:
    actor = ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=uuid4(),
        permissions=frozenset({"contacts.read"}),
        role_keys=frozenset({"EMPLOYEE"}),
        record_scope=RecordScope.ASSIGNED,
    )
    with pytest.raises(HTTPException) as error:
        await invoke_tool(cast(AsyncSession, object()), actor, "search_leads", {})
    assert error.value.status_code == 403
