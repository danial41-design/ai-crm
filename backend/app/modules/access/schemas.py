from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

MembershipStatusValue = Literal["ACTIVE", "INVITED", "DISABLED"]

class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    #: Omitted means "generate one" — the generated value comes back once, in the
    #: create response, and is never recoverable afterwards.
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role_ids: list[UUID] = Field(min_length=1, max_length=10)
    gender: str | None = Field(default=None, max_length=16)
    phone: str | None = Field(default=None, max_length=50)
    branch_ids: list[str] = Field(default_factory=list, max_length=50)
    status: MembershipStatusValue = "ACTIVE"


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: EmailStr | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=10)
    gender: str | None = Field(default=None, max_length=16)
    phone: str | None = Field(default=None, max_length=50)
    branch_ids: list[str] | None = Field(default=None, max_length=50)
    status: MembershipStatusValue | None = None


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str | None = Field(default=None, min_length=8, max_length=128)


class RoleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    #: Seniority. Bounded so a custom role cannot be written above the owner.
    rank: int = Field(default=100, ge=1, le=1000)
    is_active: bool = True
    #: Which preset the form was filled from, recorded so the editor can show it
    #: again. It is not a grant: `menu_items` and `permissions` below are what the
    #: role actually gets, whether or not they still match the preset.
    template: str | None = Field(default=None, max_length=32)
    menu_items: list[str] = Field(default_factory=list, max_length=64)
    permissions: list[str] = Field(default_factory=list, max_length=300)


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    rank: int | None = Field(default=None, ge=1, le=1000)
    is_active: bool | None = None
    template: str | None = Field(default=None, max_length=32)
    menu_items: list[str] | None = Field(default=None, max_length=64)
    permissions: list[str] | None = Field(default=None, max_length=300)
