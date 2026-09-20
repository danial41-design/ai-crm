from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_JWT_SECRETS = {
    "development-secret-change-me-123456",
    "local-development-secret-change-before-production-1234",
    "replace-with-at-least-32-random-characters",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_env: str = "development"
    app_name: str = "Universal AI CRM"
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+asyncpg://crm:crm@localhost:5432/crm"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = Field(min_length=32, default="development-secret-change-me-123456")
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "universal-ai-crm"
    jwt_audience: str = "universal-ai-crm-api"
    access_token_minutes: int = 30
    refresh_token_days: int = 14
    openai_api_key: str | None = None
    gemini_api_key: str | None = None
    openrouter_api_key: str | None = None
    openrouter_model: str = "nvidia/nemotron-3.5-lightning:free"
    claude_api_key: str | None = None
    anthropic_api_key: str | None = None
    claude_model: str = "claude-haiku-4-5"
    anthropic_model: str = "claude-haiku-4-5"
    claude_timeout_seconds: int = 45
    #: Which LLM backend answers. "auto" prefers Claude/OpenAI/OpenRouter when key is present,
    #: or falls back to Gemini.
    ai_provider: str = "auto"
    #: Gemini model name. Kept separate from `openai_model`: sending either name to the
    #: other vendor is an immediate 4xx.
    ai_model: str = "gemini-1.5-flash"
    openai_model: str = "gpt-4o-mini"
    #: Low-latency speech model used by the browser call rehearsal.
    # Voice rehearsals prioritise reliable speech understanding and instruction
    # following over the cheapest possible audio token price. Deployments may
    # still override this with OPENAI_REALTIME_MODEL.
    openai_realtime_model: str = "gpt-realtime-2"
    openai_timeout_seconds: int = 45
    #: Model for internal, non client-facing work - conversation summaries and the like.
    #: Kept separate so the cheap model can do the bookkeeping while a stronger one
    #: writes the message a client will actually read.
    ai_summary_model: str = "gpt-4o-mini"
    #: Routine CSV mapping uses the cheap model; set this explicitly to a stronger
    #: model only for tenants that need it.
    ai_import_model: str = "gpt-4o-mini"
    #: Hard ceiling on a generated client message, in tokens. A WhatsApp reply that runs
    #: past this is not truncated politely - it is a prompt that has stopped obeying.
    ai_draft_max_tokens: int = 700
    #: Development-only diagnostic switch. Prompts contain client and conversation
    #: data, so production must keep this disabled unless debugging a specific call.
    ai_log_prompts: bool = False
    #: Bound prompt size and cost for reactive WhatsApp turns.
    autopilot_history_limit: int = 10
    autopilot_prompt_chars: int = 2500
    #: Speech-to-text model for inbound WhatsApp voice notes. Separate from
    #: `knowledge_transcribe_model`: that one transcribes uploaded material on a
    #: background worker, this one runs inline on a client's incoming message.
    openai_transcription_model: str = "gpt-4o-transcribe"
    cors_origins: str = "http://localhost:3000"
    #: Comma-separated allow-list for the operator console. This is intentionally
    #: separate from tenant roles: an OWNER of one customer organization must not
    #: gain access to every organization in IFlowCRM.
    platform_admin_emails: str = ""
    hitl_ttl_seconds: int = 900
    ai_clarification_ttl_seconds: int = 1800
    ai_min_confidence: float = 0.55
    outbox_relay_seconds: int = 10
    automation_poll_seconds: int = 15
    #: A client waiting for a WhatsApp reply notices latency an internal automation
    #: never has to justify, so this polls faster than automation_poll_seconds.
    autopilot_poll_seconds: int = 5
    #: Proactive follow-ups are not latency-sensitive the way a reply is -- a scan
    #: every few minutes is plenty, and each poll is a heavier query than the
    #: single-event relay above.
    autopilot_touch_poll_seconds: int = 120
    autonomy_confidence_threshold: float = 0.90
    #: Where uploaded knowledge-base originals live. The API and the Celery worker both
    #: read and write here, so in Docker this must be a volume both containers share.
    knowledge_storage_dir: str = "./var/knowledge"
    #: Upper bound on one upload. Per-kind limits in modules/knowledge/media.py are
    #: tighter; this is the ceiling nothing may cross whatever its type claims to be.
    knowledge_max_upload_mb: int = 10
    #: Transcribe audio and video on upload. Costs money per file, unlike every other
    #: extractor here, so it is a switch rather than an assumption.
    knowledge_transcribe_media: bool = True
    knowledge_transcribe_model: str = "whisper-1"
    waha_base_url: str = "http://waha:3000"
    waha_api_key: str = "my_secret_key"
    #: How the WAHA container reaches this API back, for the webhook it registers.
    #: A container cannot call the operator-facing hostname, so this is its own value.
    backend_internal_url: str = "http://backend:8000"
    log_level: str = "INFO"
    # ZAKAZ_SUBPATH_DEPLOYMENT_V1
    api_root_path: str = ""  # e.g. "/zakaz/api" when served behind a path-prefixed reverse proxy

    @property
    def resolved_ai_provider(self) -> str:
        """The backend a call will actually go to, with "auto" already decided."""
        choice = self.ai_provider.strip().lower()
        if choice in {"openai", "gemini", "openrouter", "claude", "anthropic"}:
            return "claude" if choice == "anthropic" else choice
        if self.openrouter_api_key:
            return "openrouter"
        if self.openai_api_key:
            return "openai"
        if self.claude_api_key or self.anthropic_api_key:
            return "claude"
        return "gemini"

    @model_validator(mode="after")
    def production_secrets_must_be_explicit(self) -> "Settings":
        if self.app_env.lower() == "production" and self.jwt_secret in INSECURE_JWT_SECRETS:
            raise ValueError("JWT_SECRET must be explicitly configured in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def platform_admin_email_set(self) -> frozenset[str]:
        return frozenset(
            item.strip().lower() for item in self.platform_admin_emails.split(",") if item.strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
