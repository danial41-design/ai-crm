from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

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
from app.modules.leads.schemas import LeadCreate, LeadUpdate
from app.modules.pipelines.schemas import PipelineCreate, StageCreate


class StrictToolModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolInvocationOutput(StrictToolModel):
    status: Literal["success", "confirmation_required"]
    data: Any = None
    affected_count: int = 0
    affected_entities: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    audit_ids: list[str] = Field(default_factory=list)
    execution_id: str
    pending_action_id: str | None = None
    expected_version: int | None = None
    risk_level: str | None = None
    preview: dict[str, Any] | None = None
    expires_at: str | None = None


class EmptyInput(StrictToolModel):
    pass


class DiagnoseAutopilotInput(StrictToolModel):
    question: str = Field(min_length=2, max_length=2000)
    lead_id: UUID | None = None


class OperatorQuestionInput(StrictToolModel):
    question: str = Field(min_length=2, max_length=10000)


class SearchInput(StrictToolModel):
    query: str | None = Field(default=None, max_length=200)


class AnalyticsInput(StrictToolModel):
    days: int = Field(default=30, ge=1, le=366)


class ContactIdInput(StrictToolModel):
    contact_id: UUID


class CompanyIdInput(StrictToolModel):
    company_id: UUID


class LeadIdInput(StrictToolModel):
    lead_id: UUID


class PrioritizeLeadTouchInput(StrictToolModel):
    query: str = Field(
        min_length=2,
        max_length=200,
        description="Lead title, contact name, phone number or email",
    )


class SwapLeadTouchSlotsInput(StrictToolModel):
    first_query: str = Field(min_length=2, max_length=200)
    second_query: str = Field(min_length=2, max_length=200)


class DealIdInput(StrictToolModel):
    deal_id: UUID


class PipelineIdInput(StrictToolModel):
    pipeline_id: UUID


class ServiceIdInput(StrictToolModel):
    service_id: UUID


class TaskIdInput(StrictToolModel):
    task_id: UUID


class StageIdInput(StrictToolModel):
    stage_id: UUID


class AutomationIdInput(StrictToolModel):
    automation_id: UUID


class CustomFieldIdInput(StrictToolModel):
    custom_field_id: UUID


class MembershipIdInput(StrictToolModel):
    membership_id: UUID


class CreateContactInput(ContactPayload):
    model_config = ConfigDict(extra="forbid")


class CreateCompanyInput(CompanyPayload):
    model_config = ConfigDict(extra="forbid")


class CreateLeadInput(LeadCreate):
    model_config = ConfigDict(extra="forbid")


class CreateDealInput(DealPayload):
    model_config = ConfigDict(extra="forbid")


class CreateServiceInput(ServicePayload):
    model_config = ConfigDict(extra="forbid")


class CreateTaskInput(TaskPayload):
    model_config = ConfigDict(extra="forbid")


class CreateEventInput(EventPayload):
    model_config = ConfigDict(extra="forbid")


class CreatePipelineInput(PipelineCreate):
    model_config = ConfigDict(extra="forbid")


class CreateStageInput(StageCreate):
    model_config = ConfigDict(extra="forbid")
    pipeline_id: UUID


class CreateAutomationInput(AutomationPayload):
    model_config = ConfigDict(extra="forbid")


class CreateCustomFieldInput(CustomFieldPayload):
    model_config = ConfigDict(extra="forbid")


class CreateTemplateInput(StrictToolModel):
    name: str = Field(min_length=1, max_length=200)
    type: str = Field(min_length=1, max_length=32)
    channel: str | None = Field(default=None, max_length=32)
    content: str = Field(min_length=1, max_length=100_000)
    variables_schema: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class CreateEmployeeInput(StrictToolModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    role_key: str = Field(min_length=1, max_length=64)


class UpdateContactInput(ContactIdInput):
    first_name: str | None = Field(default=None, min_length=1, max_length=120)
    last_name: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    company_id: UUID | None = None
    responsible_membership_id: UUID | None = None
    custom_data: dict[str, Any] | None = None
    reason: str = Field(default="AI updated contact", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateCompanyInput(CompanyIdInput):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    website: str | None = Field(default=None, max_length=500)
    phone: str | None = Field(default=None, max_length=50)
    email: EmailStr | None = None
    responsible_membership_id: UUID | None = None
    custom_data: dict[str, Any] | None = None
    reason: str = Field(default="AI updated company", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateLeadInput(LeadUpdate):
    model_config = ConfigDict(extra="forbid")
    lead_id: UUID


class UpdateDealInput(DealIdInput):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: str | None = Field(default=None, min_length=1, max_length=32)
    amount: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    responsible_membership_id: UUID | None = None
    custom_data: dict[str, Any] | None = None
    reason: str = Field(default="AI updated deal", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateServiceInput(ServiceIdInput):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    price: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    active: bool | None = None
    custom_data: dict[str, Any] | None = None
    reason: str = Field(default="AI updated service", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateTaskInput(TaskIdInput):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    description: str | None = None
    status: str | None = Field(default=None, min_length=1, max_length=32)
    priority: str | None = Field(default=None, min_length=1, max_length=32)
    due_at: datetime | None = None
    assignee_membership_id: UUID | None = None
    reason: str = Field(default="AI updated task", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateEventInput(StrictToolModel):
    event_id: UUID
    title: str | None = Field(default=None, min_length=1, max_length=240)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    location: str | None = Field(default=None, max_length=500)
    reason: str = Field(default="AI updated event", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdatePipelineInput(PipelineIdInput):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    settings: dict[str, Any] | None = None
    reason: str = Field(default="AI updated pipeline", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateStageInput(StageIdInput):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    position: int | None = Field(default=None, ge=0)
    probability: int | None = Field(default=None, ge=0, le=100)
    type: str | None = Field(default=None, min_length=1, max_length=32)
    settings: dict[str, Any] | None = None
    reason: str = Field(default="AI updated stage", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateEmployeeInput(MembershipIdInput):
    role_keys: list[str] | None = Field(default=None, min_length=1, max_length=20)
    status: Literal["ACTIVE", "INVITED", "DISABLED"] | None = None
    reason: str = Field(default="AI updated employee", min_length=3, max_length=1000)


class UpdateAutomationInput(AutomationIdInput):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: str | None = Field(default=None, min_length=1, max_length=32)
    trigger: dict[str, Any] | None = None
    conditions: dict[str, Any] | None = None
    delay: dict[str, Any] | None = None
    actions: list[dict[str, Any]] | None = Field(default=None, min_length=1, max_length=20)
    reason: str = Field(default="AI updated automation", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateCustomFieldInput(CustomFieldIdInput):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    required: bool | None = None
    config: dict[str, Any] | None = None
    active: bool | None = None
    reason: str = Field(default="AI updated custom field", min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class MoveLeadInput(StrictToolModel):
    lead_id: UUID
    target_pipeline_id: UUID
    target_stage_id: UUID
    reason: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class MoveDealInput(StrictToolModel):
    deal_id: UUID
    target_pipeline_id: UUID
    target_stage_id: UUID
    reason: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class DeleteReasonInput(StrictToolModel):
    reason: str | None = Field(default=None, min_length=3, max_length=1000)


class DeleteContactInput(ContactIdInput, DeleteReasonInput):
    pass


class DeleteCompanyInput(CompanyIdInput, DeleteReasonInput):
    pass


class DeleteLeadInput(LeadIdInput, DeleteReasonInput):
    pass


class DeleteDealInput(DealIdInput, DeleteReasonInput):
    pass


class DeleteServiceInput(ServiceIdInput, DeleteReasonInput):
    pass


class DeleteTaskInput(TaskIdInput, DeleteReasonInput):
    pass


class DeleteStageInput(StageIdInput, DeleteReasonInput):
    pass


class DeleteAutomationInput(AutomationIdInput, DeleteReasonInput):
    pass


class DeleteCustomFieldInput(CustomFieldIdInput, DeleteReasonInput):
    pass


class DeleteEmployeeInput(MembershipIdInput, DeleteReasonInput):
    pass


class DeletePipelineInput(PipelineIdInput, DeleteReasonInput):
    pass


class BulkMoveLeadsInput(StrictToolModel):
    lead_ids: list[UUID] = Field(min_length=1, max_length=500)
    target_pipeline_id: UUID
    target_stage_id: UUID
    reason: str = Field(default="AI bulk lead move", min_length=3, max_length=1000)


class BulkLeadValues(StrictToolModel):
    responsible_membership_id: UUID | None = None
    source: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, min_length=1, max_length=32)


class BulkUpdateLeadsInput(StrictToolModel):
    lead_ids: list[UUID] = Field(min_length=1, max_length=500)
    values: BulkLeadValues
    reason: str = Field(default="AI bulk lead update", min_length=3, max_length=1000)


class BulkDeleteLeadsInput(StrictToolModel):
    lead_ids: list[UUID] = Field(min_length=1, max_length=500)
    reason: str = Field(default="AI bulk lead deletion", min_length=3, max_length=1000)


class SendMessageInput(StrictToolModel):
    contact_id: UUID
    body: str = Field(min_length=1, max_length=4000)
    reason: str = Field(default="AI message send", min_length=3, max_length=1000)


class SendClientMessageInput(StrictToolModel):
    """One client message that may carry knowledge-base materials.

    Kept apart from :class:`SendMessageInput` rather than growing it a field: the two
    have different preview shapes and different revalidation rules, and widening the
    plain send would change a tool the existing prompts and tests already rely on.
    """

    contact_id: UUID
    body: str = Field(min_length=1, max_length=4000)
    #: Three is the executor's ceiling; the drafting path offers one.
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)
    reason: str = Field(
        default="Подготовлено ИИ и подтверждено менеджером", min_length=3, max_length=1000
    )


class BulkSendMessagesInput(StrictToolModel):
    recipient_ids: list[UUID] = Field(min_length=1, max_length=500)
    template_id: UUID
    channel: str = Field(min_length=1, max_length=32)
    reason: str = Field(default="AI bulk message send", min_length=3, max_length=1000)
