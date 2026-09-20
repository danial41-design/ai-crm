"""Org-wide autopilot settings: the ceiling every stage's own configuration sits under.

A stage decides *whether* it drives a conversation; these settings decide whether the
autopilot may act on the organization's behalf at all right now -- the master switch,
the hours it may write first, and how far apart its own outbound messages must land.
Stored in ``Organization.settings["autopilot"]`` rather than a dedicated table: there
is exactly one of these per tenant, and it changes by hand, not by migration.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SETTINGS_KEY = "autopilot"
TELEPHONY_SETTINGS_KEY = "telephony"
WORKSPACE_PROFILE_KEY = "workspace_profile"
WorkspaceProfile = Literal["IFLOW", "ALFA", "HYBRID"]
VoiceName = Literal[
    "alloy", "ash", "ballad", "coral", "echo", "fable", "onyx", "nova", "sage",
    "shimmer", "verse", "marin", "cedar",
]


class WorkspaceProfileUpdate(BaseModel):
    """Controls which product surface an organization works in.

    The profile changes navigation and analytics scope only; it never deletes
    operational records or turns AI on by itself.
    """

    model_config = ConfigDict(extra="forbid")

    profile: WorkspaceProfile


class OnboardingPreferences(BaseModel):
    """Profile-specific setup choices collected after registration."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sources: list[str] = Field(default_factory=list, max_length=20)
    actions: list[str] = Field(default_factory=list, max_length=20)
    description: str = Field(default="", max_length=4000)
    process: str = Field(default="", max_length=4000)


class TelephonySettings(BaseModel):
    """Tenant-owned policy for the future voice channel.

    Credentials deliberately do not live here. A provider connection will be an
    Integration with a secret reference; this object only stores safe operating
    policy that the calls screen may display.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    enabled: bool = False
    ai_enabled: bool = False
    provider: Literal["SIP", "TWILIO", "ZADARMA", "ASTERISK", "CUSTOM"] = "SIP"
    connection_name: str = Field(default="", max_length=120)
    outbound_number: str = Field(default="", max_length=32)
    transfer_number: str = Field(default="", max_length=32)
    active_hours: tuple[int, int] | None = (9, 20)
    max_attempts_per_lead_per_day: int = Field(default=1, ge=1, le=10)
    max_call_duration_minutes: int = Field(default=10, ge=1, le=60)
    silence_timeout_seconds: int = Field(default=8, ge=3, le=30)
    record_calls: bool = False
    announce_ai: bool = True
    #: Built-in OpenAI voice used for browser rehearsals and future AI calls.
    voice: VoiceName = "marin"
    recording_notice: str = Field(
        default="Разговор может быть записан для улучшения качества обслуживания.",
        max_length=300,
    )

    @model_validator(mode="after")
    def _check_hours(self) -> TelephonySettings:
        if self.active_hours is not None:
            start, end = self.active_hours
            if not (0 <= start <= 23 and 0 <= end <= 23):
                raise ValueError("active_hours must be within 0..23")
        if self.ai_enabled and not self.enabled:
            raise ValueError("ai_enabled requires telephony to be enabled")
        return self


class AutopilotOrgSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: What the business is and what it is trying to sell, in the owner's own
    #: words. Every stage's own goal and strategy still decide what a given
    #: conversation is trying to accomplish -- this is the identity and offer
    #: underneath all of them, given the same weight in every prompt the
    #: autopilot writes from (first contact, reminder, or a live reply), not a
    #: single stage's private context.
    business_context: str = Field(default="", max_length=4000)

    #: An owner-approved personal name the bot may use when opening a new cold
    #: conversation and when a recipient asks who initiated it. Keeping it
    #: separate from the free-form business prompt prevents the model from
    #: mistaking a client name for its own.
    sender_name: str = Field(default="", max_length=80)

    #: Kill switch for every autonomous action -- reactive replies and proactive
    #: sends alike. Off means the AI does nothing anywhere in the organization,
    #: whatever an individual stage is configured to do.
    ai_enabled: bool = True

    #: Local hours the autopilot may write first (proactive: initial contact,
    #: reminders). Does not gate replying to a client who is actively messaging --
    #: silencing a reply to someone chatting at 21:00 is not what this is for.
    #: Defaults to no restriction: an owner opts into a window explicitly rather
    #: than every new tenant silently inheriting one nobody chose.
    active_hours: tuple[int, int] | None = None

    #: Random pause range between two successive autonomous (AI-initiated) sends
    #: for this organization, in minutes. This is what keeps a fresh import of
    #: hundreds of contacts from going out as one burst -- WhatsApp's own
    #: anti-spam heuristics react to volume and cadence, not just message content.
    send_pause_min_minutes: int = Field(default=20, ge=0, le=1440)
    send_pause_max_minutes: int = Field(default=30, ge=0, le=1440)

    #: When on, the engine writes nothing on its own: every first contact and
    #: reminder is held as an AutopilotDraft for a human to review, edit-by-send-
    #: as-is-or-reject. Off means the current behaviour -- the autopilot sends
    #: directly, which is what "writes first" means the rest of the time.
    drafts_only: bool = False

    #: A short debounce lets a client finish a sequence of separate WhatsApp
    #: bubbles before the model reads and answers the whole thought. Zero keeps
    #: an explicitly requested immediate reply.
    reply_after_inbound_seconds: int = Field(default=8, ge=0, le=120)

    followup_delay_minutes: int = Field(default=60, ge=1, le=10080)
    progressive_intervals_days: list[int] = Field(
        default_factory=lambda: [1, 3, 7, 15, 31, 63, 99], min_length=1, max_length=20
    )
    # Deprecated input-only fields. They stay here solely so old organization
    # JSON remains readable, but are never written back or exposed to the UI:
    # the last progressive interval now ends with deletion immediately.
    progressive_final_wait_days: int = Field(default=0, ge=0, le=99, exclude=True)
    delete_after_progressive: bool = Field(default=True, exclude=True)

    @model_validator(mode="after")
    def _check(self) -> AutopilotOrgSettings:
        intervals = self.progressive_intervals_days
        if any(day < 1 or day > 99 for day in intervals) or any(
            right <= left for left, right in zip(intervals, intervals[1:], strict=False)
        ):
            raise ValueError("progressive_intervals_days must strictly increase within 1..99")
        if self.send_pause_max_minutes < self.send_pause_min_minutes:
            raise ValueError("send_pause_max_minutes must be >= send_pause_min_minutes")
        if self.active_hours is not None:
            start, end = self.active_hours
            if not (0 <= start <= 23 and 0 <= end <= 23):
                raise ValueError("active_hours must be within 0..23")
        return self


class OrganizationUpdate(BaseModel):
    """Editable identity fields of the current organization.

    ``settings`` is intentionally absent: it contains server-managed state and
    has dedicated endpoints, so a profile form can never overwrite it.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=200)
    country: str = Field(min_length=2, max_length=2, pattern=r"^[A-Z]{2}$")
    city: str = Field(min_length=1, max_length=120)
    timezone: str = Field(min_length=1, max_length=64)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    business_type: str = Field(min_length=1, max_length=120)
    ai_sender_name: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def _timezone_exists(self) -> OrganizationUpdate:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("timezone must be a valid IANA timezone") from exc
        return self


def read_autopilot_settings(organization_settings: dict[str, Any] | None) -> AutopilotOrgSettings:
    """Fail closed to the safe defaults on any corruption, the same way a stage's
    own config fails closed -- a malformed blob must silence the autopilot, not
    crash every turn and every scan that reads it."""
    raw = (organization_settings or {}).get(SETTINGS_KEY)
    if not isinstance(raw, dict):
        return AutopilotOrgSettings()
    try:
        return AutopilotOrgSettings.model_validate(raw)
    except ValueError:
        return AutopilotOrgSettings(ai_enabled=False, delete_after_progressive=False)


def write_autopilot_settings(
    organization_settings: dict[str, Any] | None, config: AutopilotOrgSettings
) -> dict[str, Any]:
    """Merge into ``settings``, preserving unrelated keys. Returns a new dict --
    callers must assign it back (``organization.settings = ...``) rather than
    mutate in place, so SQLAlchemy actually sees the column changed."""
    return {**(organization_settings or {}), SETTINGS_KEY: config.model_dump(mode="json")}


def read_telephony_settings(
    organization_settings: dict[str, Any] | None,
) -> TelephonySettings:
    raw = (organization_settings or {}).get(TELEPHONY_SETTINGS_KEY)
    if not isinstance(raw, dict):
        return TelephonySettings()
    try:
        return TelephonySettings.model_validate(raw)
    except ValueError:
        return TelephonySettings(enabled=False, ai_enabled=False)


def write_telephony_settings(
    organization_settings: dict[str, Any] | None,
    config: TelephonySettings,
) -> dict[str, Any]:
    return {
        **(organization_settings or {}),
        TELEPHONY_SETTINGS_KEY: config.model_dump(mode="json"),
    }


def read_workspace_profile(
    organization_settings: dict[str, Any] | None,
) -> WorkspaceProfile:
    """Read a stable product profile while keeping pre-profile tenants usable."""
    value = (organization_settings or {}).get(WORKSPACE_PROFILE_KEY)
    if value in {"IFLOW", "ALFA", "HYBRID"}:
        return value
    # Existing tenants already expose a combined navigation. Preserve that
    # behaviour until their owner intentionally selects a narrower profile.
    return "HYBRID"


def write_workspace_profile(
    organization_settings: dict[str, Any] | None,
    profile: WorkspaceProfile,
) -> dict[str, Any]:
    return {**(organization_settings or {}), WORKSPACE_PROFILE_KEY: profile}
