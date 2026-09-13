from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from typing import cast

from pydantic import BaseModel

from app.core.permissions import PERMISSION_KEYS, WILDCARD_PERMISSION
from app.models import RiskLevel
from app.modules.ai_agent import schemas as tool_schemas
from app.modules.ai_agent.policies import (
    AuditPolicy,
    ConfirmationPolicy,
    IdempotencyPolicy,
    RetryPolicy,
    TenantScope,
)


@dataclass(frozen=True, slots=True)
class ToolDescriptor:
    key: str
    version: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    required_permissions: frozenset[str]
    risk_level: RiskLevel
    confirmation_policy: ConfirmationPolicy
    tenant_scope: TenantScope
    audit_policy: AuditPolicy
    idempotency_policy: IdempotencyPolicy
    timeout_policy: int
    retry_policy: RetryPolicy
    service_handler: str
    enabled: bool = True

    @property
    def permission(self) -> str:
        return next(iter(self.required_permissions))

    @property
    def risk(self) -> RiskLevel:
        return self.risk_level

    @property
    def confirmation(self) -> ConfirmationPolicy:
        return self.confirmation_policy

    @property
    def handler(self) -> str:
        return self.service_handler


def _tool(
    key: str,
    permission: str,
    risk: RiskLevel,
    input_model: type[BaseModel],
    service_handler: str,
    description: str,
    confirmation: ConfirmationPolicy | None = None,
) -> ToolDescriptor:
    confirmation_policy = confirmation or (
        ConfirmationPolicy.NEVER if risk == RiskLevel.READ else ConfirmationPolicy.REQUIRED
    )
    return ToolDescriptor(
        key=key,
        version="1.0.0",
        description=description,
        input_model=input_model,
        output_model=tool_schemas.ToolInvocationOutput,
        required_permissions=frozenset({permission}),
        risk_level=risk,
        confirmation_policy=confirmation_policy,
        tenant_scope=TenantScope.ACTOR_ORGANIZATION,
        audit_policy=(
            AuditPolicy.ACTIVITY_ONLY if risk == RiskLevel.READ else AuditPolicy.MUTATION_ATOMIC
        ),
        idempotency_policy=(
            IdempotencyPolicy.NONE if risk == RiskLevel.READ else IdempotencyPolicy.PENDING_ACTION
        ),
        timeout_policy=15 if risk == RiskLevel.READ else 30,
        retry_policy=RetryPolicy.SAFE_TRANSIENT if risk == RiskLevel.READ else RetryPolicy.NEVER,
        service_handler=service_handler,
    )


TOOLS = [
    _tool(
        "diagnose_autopilot",
        "audit.read",
        RiskLevel.READ,
        tool_schemas.DiagnoseAutopilotInput,
        "operator_intelligence.service.diagnose_autopilot",
        "Diagnose why the tenant's AI autopilot did not send or why it wrote a message; "
        "reads only this tenant's audit trail",
    ),
    _tool(
        "answer_crm_question",
        "ai.use",
        RiskLevel.READ,
        tool_schemas.OperatorQuestionInput,
        "operator_intelligence.service.answer_crm_question",
        "Answer a conversational CRM, sales, product or help question naturally",
    ),
    _tool(
        "search_contacts",
        "contacts.read",
        RiskLevel.READ,
        tool_schemas.SearchInput,
        "entities.service.list_entities",
        "Search tenant contacts",
    ),
    _tool(
        "get_contact",
        "contacts.read",
        RiskLevel.READ,
        tool_schemas.ContactIdInput,
        "entities.service.get_entity",
        "Get one authorized contact",
    ),
    _tool(
        "search_companies",
        "companies.read",
        RiskLevel.READ,
        tool_schemas.SearchInput,
        "entities.service.list_entities",
        "Search tenant companies",
    ),
    _tool(
        "search_leads",
        "leads.read",
        RiskLevel.READ,
        tool_schemas.SearchInput,
        "leads.service.list_leads",
        "Search tenant leads",
    ),
    _tool(
        "get_lead",
        "leads.read",
        RiskLevel.READ,
        tool_schemas.LeadIdInput,
        "leads.service.get_lead",
        "Get one authorized lead",
    ),
    _tool(
        "search_deals",
        "deals.read",
        RiskLevel.READ,
        tool_schemas.SearchInput,
        "entities.service.list_entities",
        "Search tenant deals",
    ),
    _tool(
        "get_deal",
        "deals.read",
        RiskLevel.READ,
        tool_schemas.DealIdInput,
        "entities.service.get_entity",
        "Get one authorized deal",
    ),
    _tool(
        "get_pipelines",
        "pipelines.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "pipelines.service.list_pipelines",
        "List tenant pipelines",
    ),
    _tool(
        "get_pipeline",
        "pipelines.read",
        RiskLevel.READ,
        tool_schemas.PipelineIdInput,
        "pipelines.service.get_pipeline",
        "Get pipeline with stages",
    ),
    _tool(
        "get_services",
        "services.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "entities.service.list_entities",
        "List services",
    ),
    _tool(
        "get_employees",
        "users.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "memberships.service.list_memberships",
        "List organization employees",
    ),
    _tool(
        "get_tasks",
        "tasks.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "entities.service.list_entities",
        "List authorized tasks",
    ),
    _tool(
        "get_calendar",
        "calendar.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "entities.service.list_entities",
        "List authorized calendar events",
    ),
    _tool(
        "get_analytics",
        "analytics.read",
        RiskLevel.READ,
        tool_schemas.AnalyticsInput,
        "analytics.service.get_analytics",
        "Calculate CRM analytics",
    ),
    _tool(
        "get_automations",
        "automations.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "entities.service.list_entities",
        "List automation definitions",
    ),
    _tool(
        "get_messages",
        "messages.read",
        RiskLevel.READ,
        tool_schemas.EmptyInput,
        "messages.service.list_messages",
        "List authorized messages",
    ),
]

CREATE_TOOLS: list[tuple[str, str, type[BaseModel], str]] = [
    (
        "create_contact",
        "contacts.create",
        tool_schemas.CreateContactInput,
        "entities.service.create_entity",
    ),
    (
        "create_company",
        "companies.create",
        tool_schemas.CreateCompanyInput,
        "entities.service.create_entity",
    ),
    ("create_lead", "leads.create", tool_schemas.CreateLeadInput, "leads.service.create_lead"),
    ("create_deal", "deals.create", tool_schemas.CreateDealInput, "entities.service.create_entity"),
    (
        "create_service",
        "services.create",
        tool_schemas.CreateServiceInput,
        "entities.service.create_entity",
    ),
    ("create_task", "tasks.create", tool_schemas.CreateTaskInput, "entities.service.create_entity"),
    (
        "create_event",
        "calendar.create",
        tool_schemas.CreateEventInput,
        "entities.service.create_entity",
    ),
    (
        "create_pipeline",
        "pipelines.create",
        tool_schemas.CreatePipelineInput,
        "pipelines.service.create_pipeline",
    ),
    (
        "create_stage",
        "pipelines.update",
        tool_schemas.CreateStageInput,
        "pipelines.service.create_stage",
    ),
    (
        "create_automation",
        "automations.create",
        tool_schemas.CreateAutomationInput,
        "entities.service.create_entity",
    ),
    (
        "create_template",
        "templates.create",
        tool_schemas.CreateTemplateInput,
        "templates.service.create_template",
    ),
    (
        "create_custom_field",
        "custom_fields.create",
        tool_schemas.CreateCustomFieldInput,
        "entities.service.create_entity",
    ),
    (
        "create_employee",
        "users.invite",
        tool_schemas.CreateEmployeeInput,
        "memberships.service.invite_membership",
    ),
]

UPDATE_TOOLS: list[tuple[str, str, type[BaseModel], str]] = [
    (
        "update_contact",
        "contacts.update",
        tool_schemas.UpdateContactInput,
        "entities.service.update_entity",
    ),
    (
        "update_company",
        "companies.update",
        tool_schemas.UpdateCompanyInput,
        "entities.service.update_entity",
    ),
    ("update_lead", "leads.update", tool_schemas.UpdateLeadInput, "leads.service.update_lead"),
    ("update_deal", "deals.update", tool_schemas.UpdateDealInput, "entities.service.update_entity"),
    (
        "update_service",
        "services.update",
        tool_schemas.UpdateServiceInput,
        "entities.service.update_entity",
    ),
    ("update_task", "tasks.update", tool_schemas.UpdateTaskInput, "entities.service.update_entity"),
    (
        "update_event",
        "calendar.update",
        tool_schemas.UpdateEventInput,
        "entities.service.update_entity",
    ),
    (
        "update_pipeline",
        "pipelines.update",
        tool_schemas.UpdatePipelineInput,
        "pipelines.service.update_pipeline",
    ),
    (
        "update_stage",
        "pipelines.update",
        tool_schemas.UpdateStageInput,
        "pipelines.service.update_stage",
    ),
    (
        "update_employee",
        "users.update",
        tool_schemas.UpdateEmployeeInput,
        "memberships.service.update_membership",
    ),
    (
        "update_automation",
        "automations.update",
        tool_schemas.UpdateAutomationInput,
        "entities.service.update_entity",
    ),
    (
        "update_custom_field",
        "custom_fields.update",
        tool_schemas.UpdateCustomFieldInput,
        "entities.service.update_entity",
    ),
]

DELETE_TOOLS: list[tuple[str, str, type[BaseModel], str]] = [
    (
        "delete_contact",
        "contacts.delete",
        tool_schemas.DeleteContactInput,
        "entities.service.delete_entity",
    ),
    (
        "delete_company",
        "companies.delete",
        tool_schemas.DeleteCompanyInput,
        "entities.service.delete_entity",
    ),
    ("delete_lead", "leads.delete", tool_schemas.DeleteLeadInput, "leads.service.delete_lead"),
    ("delete_deal", "deals.delete", tool_schemas.DeleteDealInput, "entities.service.delete_entity"),
    (
        "delete_service",
        "services.delete",
        tool_schemas.DeleteServiceInput,
        "entities.service.delete_entity",
    ),
    ("delete_task", "tasks.delete", tool_schemas.DeleteTaskInput, "entities.service.delete_entity"),
    (
        "delete_stage",
        "pipelines.delete_stage",
        tool_schemas.DeleteStageInput,
        "pipelines.service.delete_stage",
    ),
    (
        "delete_automation",
        "automations.delete",
        tool_schemas.DeleteAutomationInput,
        "entities.service.delete_entity",
    ),
    (
        "delete_custom_field",
        "custom_fields.delete",
        tool_schemas.DeleteCustomFieldInput,
        "entities.service.delete_entity",
    ),
    (
        "delete_employee",
        "users.remove",
        tool_schemas.DeleteEmployeeInput,
        "memberships.service.remove_membership",
    ),
    (
        "delete_pipeline",
        "pipelines.delete",
        tool_schemas.DeletePipelineInput,
        "pipelines.service.delete_pipeline",
    ),
]

for key, permission, schema, handler in CREATE_TOOLS + UPDATE_TOOLS:
    TOOLS.append(_tool(key, permission, RiskLevel.WRITE, schema, handler, key.replace("_", " ")))

TOOLS.extend(
    [
        _tool(
            "move_lead",
            "leads.move",
            RiskLevel.WRITE,
            tool_schemas.MoveLeadInput,
            "leads.service.move_lead",
            "Move lead through validated FSM",
        ),
        _tool(
            "prioritize_lead_touch",
            "leads.update",
            RiskLevel.WRITE,
            tool_schemas.PrioritizeLeadTouchInput,
            "leads.service.prioritize_lead_touch_by_query",
            "Put one tenant lead first in the autonomous touch queue and repace "
            "the remaining queue",
        ),
        _tool(
            "swap_lead_touch_slots",
            "leads.update",
            RiskLevel.WRITE,
            tool_schemas.SwapLeadTouchSlotsInput,
            "leads.service.swap_lead_touch_slots_by_query",
            "Atomically exchange the scheduled touch times of two tenant leads",
        ),
        _tool(
            "send_message",
            "messages.send",
            RiskLevel.WRITE,
            tool_schemas.SendMessageInput,
            "messages.service.send_message",
            "Send one message to a contact through a connected channel",
        ),
        _tool(
            "send_client_message",
            "messages.send",
            RiskLevel.WRITE,
            tool_schemas.SendClientMessageInput,
            "outreach.service.send_client_message",
            "Send one message with optional knowledge-base attachments",
        ),
        _tool(
            "move_deal",
            "deals.move",
            RiskLevel.WRITE,
            tool_schemas.MoveDealInput,
            "deals.service.move_deal",
            "Move deal through validated FSM",
        ),
    ]
)

for key, permission, schema, handler in DELETE_TOOLS:
    TOOLS.append(
        _tool(key, permission, RiskLevel.DESTRUCTIVE, schema, handler, key.replace("_", " "))
    )

BULK_TOOLS: list[tuple[str, str, type[BaseModel], str]] = [
    (
        "bulk_move_leads",
        "leads.bulk_move",
        tool_schemas.BulkMoveLeadsInput,
        "leads.service.bulk_move_leads",
    ),
    (
        "bulk_update_leads",
        "leads.bulk_update",
        tool_schemas.BulkUpdateLeadsInput,
        "leads.service.bulk_update_leads",
    ),
    (
        "bulk_delete_leads",
        "leads.delete",
        tool_schemas.BulkDeleteLeadsInput,
        "leads.service.bulk_delete_leads",
    ),
    (
        "bulk_send_messages",
        "messages.bulk_send",
        tool_schemas.BulkSendMessagesInput,
        "messages.service.bulk_send_messages",
    ),
]

for key, permission, schema, handler in BULK_TOOLS:
    TOOLS.append(_tool(key, permission, RiskLevel.BULK, schema, handler, key.replace("_", " ")))


def resolve_service_handler(path: str) -> Callable[..., object]:
    try:
        module_path, function_name = path.rsplit(".", 1)
        module = import_module(f"app.modules.{module_path}")
        handler = getattr(module, function_name)
    except (ImportError, AttributeError, ValueError) as exc:
        raise RuntimeError(f"Missing service handler: {path}") from exc
    if not callable(handler):
        raise RuntimeError(f"Invalid service handler: {path}")
    return cast(Callable[..., object], handler)


def validate_registry(tools: list[ToolDescriptor]) -> None:
    identities: set[tuple[str, str]] = set()
    active_keys: set[str] = set()
    known_permissions = PERMISSION_KEYS | {WILDCARD_PERMISSION}
    for descriptor in tools:
        identity = (descriptor.key, descriptor.version)
        if identity in identities:
            raise RuntimeError(f"Duplicate AI tool version: {descriptor.key}@{descriptor.version}")
        identities.add(identity)
        if descriptor.enabled and descriptor.key in active_keys:
            raise RuntimeError(f"Multiple active versions for AI tool: {descriptor.key}")
        if descriptor.enabled:
            active_keys.add(descriptor.key)
        if (
            not descriptor.required_permissions
            or not descriptor.required_permissions <= known_permissions
        ):
            raise RuntimeError(f"Missing or unknown permission for {descriptor.key}")
        if not issubclass(descriptor.input_model, BaseModel) or not issubclass(
            descriptor.output_model, BaseModel
        ):
            raise RuntimeError(f"Missing schema for {descriptor.key}")
        if not descriptor.service_handler.strip():
            raise RuntimeError(f"Missing service handler for {descriptor.key}")
        resolve_service_handler(descriptor.service_handler)
        if descriptor.timeout_policy <= 0:
            raise RuntimeError(f"Invalid timeout policy for {descriptor.key}")
        if (
            descriptor.risk_level == RiskLevel.READ
            and descriptor.confirmation_policy != ConfirmationPolicy.NEVER
        ):
            raise RuntimeError(f"Unsafe READ confirmation policy for {descriptor.key}")
        if (
            descriptor.risk_level != RiskLevel.READ
            and descriptor.confirmation_policy != ConfirmationPolicy.REQUIRED
        ):
            raise RuntimeError(f"Unsafe confirmation policy for {descriptor.key}")


validate_registry(TOOLS)
REGISTRY_BY_VERSION = {(tool.key, tool.version): tool for tool in TOOLS}
REGISTRY = {tool.key: tool for tool in TOOLS if tool.enabled}
