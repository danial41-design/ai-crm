from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class WahaConnectRequest(BaseModel):
    """Operator-supplied WAHA settings.

    ``credential_ref`` names an environment variable rather than carrying the API key:
    the secret stays in the deployment's own secret store and never reaches the
    database, a GET response, an audit row or a tool argument.
    """

    model_config = ConfigDict(extra="forbid")

    base_url: str = Field(min_length=8, max_length=500)
    session: str = Field(default="default", min_length=1, max_length=64)
    credential_ref: str = Field(pattern=r"^env:[A-Z][A-Z0-9_]{2,63}$")


class IntegrationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    provider: str
    status: str
    credential_ref: str | None
    config: dict[str, str]
    last_error: str | None


class WahaConnectResponse(BaseModel):
    """The webhook token is returned exactly once, at connect time.

    Only its hash is stored, so a lost token is re-issued by reconnecting rather than
    read back out of the CRM.
    """

    model_config = ConfigDict(extra="forbid")

    integration: IntegrationOut
    #: Path only. The caller already knows the public API origin; the server behind a
    #: proxy does not, and guessing it would hand the operator a wrong URL.
    webhook_path: str
    webhook_token: str


class InstagramConnectRequest(BaseModel):
    """Tenant-owned Meta credentials, stored only as environment references."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    account_id: str = Field(pattern=r"^[0-9]{3,40}$")
    api_version: str = Field(default="v25.0", pattern=r"^v[0-9]{1,2}\.[0-9]+$")
    credential_ref: str = Field(pattern=r"^env:[A-Z][A-Z0-9_]{2,63}$")
    app_secret_ref: str = Field(pattern=r"^env:[A-Z][A-Z0-9_]{2,63}$")


class AlfaCRMImportRequest(BaseModel):
    """Credentials are used for this import only and are never persisted."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hostname: str = Field(min_length=4, max_length=253)
    email: str = Field(min_length=3, max_length=320)
    api_key: SecretStr
    branch_ids: list[int] = Field(default_factory=list, max_length=100)

    @field_validator("hostname")
    @classmethod
    def clean_hostname(cls, value: str) -> str:
        return value.removeprefix("https://").strip().strip("/").lower()


class AlfaCRMImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branches: list[dict]
    counts: dict[str, int]
    errors: list[str]
    imported_at: str


class AlfaCRMImportJobOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    status: str
    progress_current: int
    progress_total: int
    progress_percent: int
    current_section: str | None
    branches: list[dict]
    counts: dict[str, int]
    errors: list[str]
    started_at: str | None
    finished_at: str | None
