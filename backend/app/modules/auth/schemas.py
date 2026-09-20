from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)
    organization_name: str = Field(min_length=2, max_length=200)
    country: str = Field(min_length=2, max_length=2)
    city: str = Field(min_length=1, max_length=120)
    timezone: str = Field(min_length=1, max_length=64)
    currency: str = Field(min_length=3, max_length=3)
    business_type: str = Field(min_length=1, max_length=120)
    workspace_profile: Literal["IFLOW", "ALFA", "HYBRID"] = "HYBRID"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    membership_id: UUID | None = None


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user_id: UUID
    membership_id: UUID
    organization_id: UUID


class MeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    user_id: UUID
    membership_id: UUID
    organization_id: UUID
    permissions: list[str]
    roles: list[str]
    #: Sections this member may open, by menu key. Both the sidebar and the
    #: route guard read this, so a section cannot be visible in one and closed
    #: in the other.
    menu: list[str] = []
