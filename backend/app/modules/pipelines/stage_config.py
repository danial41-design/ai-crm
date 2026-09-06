"""Universal AI stage configuration.

This is the tenant-editable contract for stage goals, scenario responses and
follow-up actions. Company context comes from the organization settings. Legacy
strategy_steps, required_fields and touch.quiet_hours remain parseable for old
stored JSON but no longer guide messages, movement or time-window restrictions.

Two rules are load-bearing and deliberately asymmetric:

*Writes fail loudly.* An invalid configuration submitted through the API or by the
AI architect is rejected with a field-level 422. A business owner must never end up
with a stage that silently does nothing.

*Reads fail closed.* :func:`read_stage_config` never raises. A stage whose stored
configuration is missing, corrupt or written by a newer schema yields
:meth:`StageConfig.disabled` — no goal, no questions, no scheduled touches. A
configuration the agent cannot fully understand must make it silent, never
improvising.

Nothing here is business-specific: no lab, price file, city or other vertical
concept. Every vertical detail belongs in the tenant's own goal text, scenario
triggers and required-field keys.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

# Stage settings are a free-form JSONB blob shared with the UI. The agent
# configuration lives under one reserved key so it can never collide with
# presentation state stored alongside it.
SETTINGS_KEY: Final = "ai"

SCHEMA_VERSION: Final = 1

KEY_PATTERN: Final = r"^[a-z][a-z0-9_]{1,62}$"


class FactScope(StrEnum):
    """Lifetime of a learned fact.

    ``ORGANIZATION`` and ``CONTACT`` facts outlive the deal — a contact's role or a
    company's size stays true for the next opportunity. ``LEAD`` facts belong to
    this opportunity alone and must be asked again next time.
    """

    ORGANIZATION = "organization"
    CONTACT = "contact"
    LEAD = "lead"


class ScenarioAction(StrEnum):
    REPLY = "reply"
    SEND_TEMPLATE = "send_template"
    REPLY_STOP = "reply_stop"
    STOP = "stop"
    SILENT = "silent"
    DEFER = "defer"
    DONT_RUSH = "dont_rush"
    PROGRESSIVE = "progressive"
    HANDOFF = "handoff"


class ScheduleMode(StrEnum):
    PRESERVE = "preserve"
    DEFER = "defer"
    STOP = "stop"
    AFTER_ATTACHMENT = "after_attachment"
    EXACT_TIME = "exact_time"


class ScenarioPriority(IntEnum):
    """Which directive wins when several apply to the same turn.

    Lower sorts first. Safety outranks everything: a client who asked to never be
    contacted again is not out-prioritised by an eager follow-up rule.
    """

    SAFETY = 0
    EXPLICIT_REQUEST = 10
    CONCRETE_ACTION = 20
    FACTS_LEARNED = 30
    CONTEXTUAL_CONFIRMATION = 40
    NORMAL = 50
    PASSIVE_ACK = 60


#: Triggers the agent recognises out of the box. A tenant may configure any other
#: slug; unknown triggers are legal and simply carry NORMAL priority. Only the
#: safety-relevant ones are privileged, and that privilege is not configurable.
BUILTIN_TRIGGERS: Final[frozenset[str]] = frozenset(
    {
        "price_requested",
        "materials_requested",
        "high_interest",
        "trial_agreed",
        "objection",
        "will_review",
        "no_current_need",
        "neutral",
        "facts_learned",
        "acknowledgement",
        "reschedule_requested",
        "client_time_requested",
        "wrong_contact",
        "hard_refusal",
        "never_contact",
        "moved_closed",
    }
)

#: Events after which the agent must stop pursuing the deal, whatever the rule says.
SAFETY_TRIGGERS: Final[frozenset[str]] = frozenset(
    {"hard_refusal", "never_contact", "moved_closed", "wrong_contact"}
)

#: Actions that end the conversation and therefore carry safety priority.
_TERMINAL_ACTIONS: Final[frozenset[str]] = frozenset(
    {ScenarioAction.STOP.value, ScenarioAction.REPLY_STOP.value, ScenarioAction.HANDOFF.value}
)

#: Actions that produce no outbound message.
SILENT_ACTIONS: Final[frozenset[str]] = frozenset(
    {ScenarioAction.SILENT.value, ScenarioAction.STOP.value}
)


class RequiredField(BaseModel):
    """One fact the agent must hold before the stage is considered complete.

    A strategy step is not a question. The agent asks only when a required field is
    still unresolved, which is what keeps it from interrogating a client who has
    already answered.
    """

    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=KEY_PATTERN)
    scope: FactScope
    question: str = Field(min_length=1, max_length=500)

    #: What this fact is called in the editor. ``key`` is an ASCII identifier by
    #: construction -- it names the stored fact and must stay stable across
    #: rewordings -- so it cannot also be the owner's own wording. Without a label
    #: the editor has nothing to show but the identifier, which is how a
    #: Russian-language funnel ends up displaying "interest_in_rent".
    label: str = Field(default="", max_length=120)

    #: Stable de-duplication identifier, so rewording the question text does not
    #: make the agent ask the same thing again. Defaults to ``key``.
    question_key: str = Field(default="", max_length=64)

    #: Lower is asked earlier.
    priority: int = Field(default=100, ge=1, le=1000)

    #: Whether a fact inferred from conversation counts, or the client must say it.
    accept_inferred: bool = False
    min_confidence: float = Field(default=0.8, ge=0.0, le=1.0)

    #: Contradictory answers are normally left alone; set this to re-ask.
    clarify_conflict: bool = False

    #: A fact may be worth tracking without ever being worth asking about.
    askable: bool = True

    @model_validator(mode="after")
    def _default_question_key(self) -> RequiredField:
        if not self.question_key.strip():
            object.__setattr__(self, "question_key", self.key)
        return self


class ScenarioSchedule(BaseModel):
    """When the agent should come back after a scenario fires."""

    model_config = ConfigDict(extra="forbid")

    mode: ScheduleMode = ScheduleMode.PRESERVE
    delay_value: int | None = Field(default=None, ge=1, le=10_000)
    delay_unit: Literal["minutes", "hours", "days"] | None = None

    #: Follow-up ladder in ``delay_unit``, e.g. ``[1, 3, 7]`` days between touches.
    sequence: list[int] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _check_delay(self) -> ScenarioSchedule:
        if self.mode == ScheduleMode.DEFER and (self.delay_value is None or not self.delay_unit):
            raise ValueError("mode 'defer' requires delay_value and delay_unit")
        if self.sequence:
            if not self.delay_unit:
                raise ValueError("sequence requires delay_unit")
            if any(step < 1 for step in self.sequence):
                raise ValueError("sequence steps must be positive")
        return self


class ScenarioRule(BaseModel):
    """How the agent reacts to one recognised event while in this stage."""

    model_config = ConfigDict(extra="forbid")

    trigger: str = Field(pattern=KEY_PATTERN)
    event_description: str = Field(default="", max_length=500)
    action: ScenarioAction = ScenarioAction.REPLY
    next_action: Literal[
        "stage_interval", "after_delay", "progressive", "transition", "stop", "client_time"
    ] = "stage_interval"
    after_wait_action: Literal["stage_interval", "progressive"] = "stage_interval"

    @model_validator(mode="before")
    @classmethod
    def _legacy_next_action(cls, value: Any) -> Any:
        if isinstance(value, dict) and "event_description" not in value:
            trigger = str(value.get("trigger") or "")
            if trigger and trigger not in BUILTIN_TRIGGERS:
                value = {**value, "event_description": trigger.replace("_", " ")}
        if isinstance(value, dict) and "next_action" not in value:
            value = {
                **value,
                "next_action": "transition" if value.get("target_stage") else "stage_interval",
            }
        return value

    #: Template key for ``send_template``; rejected for every other action so a
    #: rule cannot look like it sends an attachment when it does not.
    template: str | None = Field(default=None, max_length=120)

    #: Stage name inside the same pipeline. Validated against real stages by
    #: :func:`unknown_target_stages`, which needs pipeline context this model
    #: does not have.
    target_stage: str | None = Field(default=None, max_length=160)

    schedule: ScenarioSchedule = Field(default_factory=ScenarioSchedule)

    #: Extra instruction merged into the prompt when this rule fires.
    instruction: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _check_action(self) -> ScenarioRule:
        self.event_description = self.event_description.strip()
        if self.trigger.startswith("event_") and not self.event_description:
            raise ValueError("Опишите событие, на которое должен реагировать ИИ")
        if self.trigger in SAFETY_TRIGGERS or self.action.value in _TERMINAL_ACTIONS:
            self.next_action = "stop"
            self.target_stage = None
        elif self.next_action == "transition":
            if not (self.target_stage or "").strip():
                raise ValueError("Выберите этап для действия «Переход»")
            # Old rules used transition as a mutually exclusive scheduling action.
            self.next_action = "stage_interval"
        if self.target_stage is not None:
            self.target_stage = self.target_stage.strip() or None
        if self.action == ScenarioAction.SEND_TEMPLATE and not (self.template or "").strip():
            raise ValueError("action 'send_template' requires a template")
        if self.action != ScenarioAction.SEND_TEMPLATE and self.template:
            raise ValueError("template is only valid for action 'send_template'")
        if self.trigger in SAFETY_TRIGGERS and self.action not in _TERMINAL_ACTIONS | {
            ScenarioAction.SILENT
        }:
            raise ValueError(
                f"trigger '{self.trigger}' must stop the conversation: "
                f"use stop, reply_stop, handoff or silent"
            )
        return self

    @property
    def priority(self) -> ScenarioPriority:
        return priority_for(self.trigger, self.action, self.target_stage)

    @property
    def sends_message(self) -> bool:
        return self.action.value not in SILENT_ACTIONS


class TransitionRules(BaseModel):
    """When the agent may move the lead out of this stage on its own."""

    model_config = ConfigDict(extra="forbid")

    #: The hard gate. With this on, an unanswered required field blocks the move
    #: even when the agent believes the stage goal is met.
    require_all_fields: bool = True

    #: ``next`` advances by position, ``stay`` never moves, ``manual`` hands the
    #: decision to a human.
    on_complete: Literal["next", "stay", "manual"] = "next"

    #: Explicit destination, overriding ``next``. Stage name in the same pipeline.
    target_stage: str | None = Field(default=None, max_length=160)

    #: Whether a move needs human confirmation through HITL before it lands.
    require_confirmation: bool = False

    @model_validator(mode="after")
    def _check_target(self) -> TransitionRules:
        if self.target_stage and self.on_complete == "stay":
            raise ValueError("on_complete 'stay' cannot declare a target_stage")
        return self


class TouchPolicy(BaseModel):
    """Whether and when the agent writes first, with no incoming message."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True

    #: Silence after the last message before the agent follows up.
    delay_hours: int = Field(default=24, ge=1, le=8760)

    #: Optional progressive ladder in days, e.g. ``[1, 3, 7, 14]``. A single
    #: legacy ``delay_hours`` remains the fallback, keeping existing funnels valid.
    sequence_days: list[int] = Field(default_factory=list, max_length=20)

    #: Follow-ups per stage. ``0`` means the agent only ever replies.
    max_touches: int = Field(default=60, ge=0, le=365)

    #: Local-time window in which the agent stays quiet, as ``[start, end]``.
    #: ``[22, 9]`` wraps midnight and is the common case.
    # Legacy storage compatibility only; proactive hours are organization-wide.
    quiet_hours: tuple[int, int] | None = None

    #: Give up on the stage once ``max_touches`` went unanswered.
    stop_after_max: bool = True

    @model_validator(mode="before")
    @classmethod
    def _ignore_removed_first_touch_delay(cls, value: Any) -> Any:
        """Accept historical stage JSON without restoring a hidden delay."""
        if isinstance(value, dict) and "initial_delay_minutes" in value:
            value = {key: item for key, item in value.items() if key != "initial_delay_minutes"}
        return value

    @model_validator(mode="after")
    def _check_quiet_hours(self) -> TouchPolicy:
        if self.quiet_hours is not None:
            start, end = self.quiet_hours
            if not (0 <= start <= 23 and 0 <= end <= 23):
                raise ValueError("quiet_hours must be hours between 0 and 23")
            if start == end:
                raise ValueError("quiet_hours start and end must differ")
        if any(days < 1 for days in self.sequence_days):
            raise ValueError("sequence_days must contain positive day intervals")
        return self


class StageConfig(BaseModel):
    """The complete agent contract for one pipeline stage."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=SCHEMA_VERSION, ge=1)

    #: Reactive switch. Off means the agent does not reply to inbound messages;
    #: planned touches remain governed by ``touch.enabled``.
    ai_enabled: bool = True

    #: Some stages should answer scenarios but never start a questionnaire —
    #: a won deal or a cold archive, for instance.
    questions_enabled: bool = True

    goal: str = Field(default="", max_length=500)
    # Legacy storage compatibility only; message prompts no longer use these steps.
    strategy_steps: list[str] = Field(default_factory=list, max_length=20)
    required_fields: list[RequiredField] = Field(default_factory=list, max_length=20)
    scenarios: list[ScenarioRule] = Field(default_factory=list, max_length=50)
    transition: TransitionRules = Field(default_factory=TransitionRules)
    touch: TouchPolicy = Field(default_factory=TouchPolicy)

    @model_validator(mode="after")
    def _check_consistency(self) -> StageConfig:
        if (self.ai_enabled or self.touch.enabled) and not self.goal.strip():
            raise ValueError("goal is required when auto replies or touches are enabled")

        steps = [step.strip() for step in self.strategy_steps]
        if any(not step for step in steps):
            raise ValueError("strategy_steps must not contain empty entries")
        if len({step.casefold() for step in steps}) != len(steps):
            raise ValueError("strategy_steps must be unique")

        keys = [item.key for item in self.required_fields]
        if len(set(keys)) != len(keys):
            raise ValueError("required_fields must have unique keys")

        question_keys = [item.question_key for item in self.required_fields]
        if len(set(question_keys)) != len(question_keys):
            raise ValueError("required_fields must have unique question_key values")

        triggers = [rule.trigger for rule in self.scenarios]
        if len(set(triggers)) != len(triggers):
            raise ValueError("scenarios must have unique triggers")
        descriptions = [
            " ".join(rule.event_description.casefold().split())
            for rule in self.scenarios
            if rule.event_description
        ]
        if len(set(descriptions)) != len(descriptions):
            raise ValueError("Одинаковое описание события не может иметь несколько сценариев")

        if self.transition.require_all_fields and not self.required_fields:
            # Not an error: a stage may gate on the goal alone. But a stage that
            # asks nothing and gates on nothing would never advance, so say so.
            if self.ai_enabled and self.transition.on_complete == "stay":
                raise ValueError(
                    "stage has no required_fields and never advances: "
                    "set on_complete or add required_fields"
                )
        return self

    @classmethod
    def disabled(cls) -> StageConfig:
        """The fail-closed configuration: the agent does nothing in this stage."""
        return cls(
            ai_enabled=False,
            questions_enabled=False,
            goal="",
            transition=TransitionRules(require_all_fields=True, on_complete="manual"),
            touch=TouchPolicy(enabled=False, max_touches=0),
        )

    def askable_fields(self) -> list[RequiredField]:
        """Required fields the agent may raise as a question, most urgent first."""
        if not (self.ai_enabled and self.questions_enabled):
            return []
        return sorted(
            (item for item in self.required_fields if item.askable),
            key=lambda item: (item.priority, item.key),
        )

    def scenario_for(self, trigger: str) -> ScenarioRule | None:
        key = str(trigger or "").strip()
        if not (self.ai_enabled and key):
            return None
        for rule in self.scenarios:
            if rule.trigger == key:
                return rule
        return None

    def to_settings(self) -> dict[str, Any]:
        """Serialize for storage under ``PipelineStage.settings[SETTINGS_KEY]``."""
        return self.model_dump(mode="json")


def priority_for(
    trigger: str, action: ScenarioAction | str, target_stage: str | None = None
) -> ScenarioPriority:
    """Rank one scenario directive.

    Ported from the ai_manager scenario engine. The ordering is intentionally not
    configurable: a tenant must not be able to rank a follow-up above a refusal.
    """
    key = str(trigger or "").strip()
    verb = action.value if isinstance(action, ScenarioAction) else str(action or "").strip()

    if key in SAFETY_TRIGGERS or verb in _TERMINAL_ACTIONS:
        return ScenarioPriority.SAFETY
    if key == "acknowledgement":
        return ScenarioPriority.PASSIVE_ACK
    if key in {"price_requested", "materials_requested"}:
        return ScenarioPriority.EXPLICIT_REQUEST
    if key in {"trial_agreed", "high_interest"}:
        return ScenarioPriority.CONCRETE_ACTION
    if (target_stage or "").strip() and verb not in SILENT_ACTIONS:
        return ScenarioPriority.CONCRETE_ACTION
    if key == "facts_learned":
        return ScenarioPriority.FACTS_LEARNED
    if key in {"neutral", "will_review", "no_current_need"}:
        return ScenarioPriority.CONTEXTUAL_CONFIRMATION
    return ScenarioPriority.NORMAL


def parse_stage_config(raw: Any) -> StageConfig:
    """Validate one raw configuration block. Raises :class:`ValidationError`."""
    return StageConfig.model_validate(raw if isinstance(raw, dict) else {})


def config_errors(raw: Any) -> list[dict[str, Any]]:
    """Field-level errors for a raw block, or ``[]`` when it is valid."""
    try:
        parse_stage_config(raw)
    except ValidationError as exc:
        return [
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "message": error["msg"],
                "type": error["type"],
            }
            for error in exc.errors()
        ]
    return []


def read_stage_config(settings: dict[str, Any] | None) -> StageConfig:
    """Read a stage's agent configuration, failing closed.

    Never raises. Absent, malformed or future-schema configuration all yield
    :meth:`StageConfig.disabled`, so an agent that cannot fully understand its
    instructions stays silent instead of guessing.
    """
    block = (settings or {}).get(SETTINGS_KEY)
    if not isinstance(block, dict):
        return StageConfig.disabled()
    if int(block.get("version") or SCHEMA_VERSION) > SCHEMA_VERSION:
        return StageConfig.disabled()
    try:
        return parse_stage_config(block)
    except ValidationError:
        return StageConfig.disabled()


def write_stage_config(settings: dict[str, Any] | None, config: StageConfig) -> dict[str, Any]:
    """Merge a configuration into stage settings, preserving unrelated keys."""
    return {**(settings or {}), SETTINGS_KEY: config.to_settings()}


def language_rule() -> str:
    """How a model-authored stage must choose the language it writes in.

    Shared for the same reason as :func:`consistency_rules`: every caller that has
    a model author a funnel produces text the owner reads daily and the agent
    sends to their clients, so none of them may quietly answer in English.
    """
    return (
        "Language: every piece of text a person will read -- stage names, goals, "
        "scenario instructions "
        "-- must be written in the same language the business owner used. Field "
        "names and enum values stay exactly as specified."
    )


def consistency_rules() -> str:
    """The cross-field rules of a stage's ``ai`` block, in prose.

    These live in ``@model_validator``s, so no JSON Schema can carry them: a model
    designing a funnel can only learn them from being told, or from having a whole
    plan rejected after the fact. Kept here, beside the validators themselves, so
    the two cannot drift -- every caller that asks a model for a StageConfig needs
    exactly this list.
    """
    return (
        "Rules an 'ai' block must satisfy that its field types alone do not show. "
        "Breaking any one of them invalidates the whole plan, not just that stage:\n"
        "- A closing stage (type WON or LOST) has nothing left to pursue: set "
        "ai_enabled false, questions_enabled false, transition.on_complete 'stay', "
        "and leave required_fields and scenarios empty.\n"
        "- Any other stage with ai_enabled true needs a non-empty goal, and must be "
        "able to finish: either give it required_fields, or set "
        "transition.on_complete to 'next' or 'manual'. A stage with ai_enabled "
        "true, no required_fields and on_complete 'stay' can never advance.\n"
        "- required_fields[].key is a NEW snake_case fact name you invent for "
        "something the agent must learn in conversation (e.g. 'budget', "
        "'preferred_start_date'). It is never a dotted CRM column name such as "
        "'contact.first_name'. Keys, and question_key values, must be unique "
        "within a stage. Because the key is a Latin-script identifier, always "
        "give the field a 'label' as well: the same thing named in the owner's "
        "own language, which is what the editor shows them.\n"
        "- strategy_steps is obsolete: always leave it empty.\n"
        "- touch.quiet_hours is obsolete: always set it to null. Proactive hours "
        "come from the organization settings; reactive replies work 24/7.\n"
        "- scenarios[].trigger must be unique within a stage.\n"
        "- scenarios[].event_description describes when the event matches, with examples. "
        "Custom event_* triggers require a non-empty description (up to 500 characters).\n"
        "- scenarios[].template may be set only when that scenario's action is "
        "'send_template', and 'send_template' requires a non-empty template.\n"
        "- These triggers are safety triggers and end the conversation: "
        + ", ".join(sorted(SAFETY_TRIGGERS))
        + ". Each MUST use action stop, reply_stop, handoff or silent -- never "
        "reply, send_template or any other action, whatever the stage is for.\n"
        "- touch.delay_hours is at least 1. For a stage that should not chase a "
        "silent client, set touch.enabled false rather than a zero delay.\n"
        "- Every target_stage, in a transition or a scenario, must name a stage "
        "that exists in this same plan."
    )


def vocabulary() -> dict[str, Any]:
    """Everything a client needs to render or generate a valid configuration.

    Served to the stage editor and handed to the AI funnel architect as its allowed
    vocabulary, so both work from the same list the validator enforces.
    """
    return {
        "version": SCHEMA_VERSION,
        "settings_key": SETTINGS_KEY,
        "scopes": [
            {"value": FactScope.ORGANIZATION.value, "outlives_deal": True},
            {"value": FactScope.CONTACT.value, "outlives_deal": True},
            {"value": FactScope.LEAD.value, "outlives_deal": False},
        ],
        "actions": [
            {"value": action.value, "sends_message": action.value not in SILENT_ACTIONS}
            for action in ScenarioAction
        ],
        "schedule_modes": [mode.value for mode in ScheduleMode],
        "delay_units": ["minutes", "hours", "days"],
        "triggers": [
            {
                "value": trigger,
                "safety": trigger in SAFETY_TRIGGERS,
                "priority": priority_for(trigger, ScenarioAction.REPLY).name,
            }
            for trigger in sorted(BUILTIN_TRIGGERS)
        ],
        "custom_trigger_pattern": KEY_PATTERN,
        "on_complete": ["next", "stay", "manual"],
        "defaults": StageConfig(goal="—").to_settings(),
        "limits": {
            "strategy_steps": 20,
            "required_fields": 20,
            "scenarios": 50,
            "goal_length": 500,
            "question_length": 500,
        },
    }


def unknown_target_stages(config: StageConfig, stage_names: set[str]) -> list[str]:
    """Stage names the configuration points at that do not exist in the pipeline.

    A dangling ``target_stage`` is the one error this schema cannot catch on its
    own: the caller supplies the pipeline's real stage names.
    """
    known = {name.strip().casefold() for name in stage_names}
    referenced = [rule.target_stage for rule in config.scenarios if rule.target_stage]
    if config.transition.target_stage:
        referenced.append(config.transition.target_stage)
    missing: list[str] = []
    for name in referenced:
        cleaned = name.strip()
        if cleaned.casefold() not in known and cleaned not in missing:
            missing.append(cleaned)
    return missing
