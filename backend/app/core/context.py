from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class RecordScope(StrEnum):
    ALL = "ALL"
    ASSIGNED = "ASSIGNED"


@dataclass(frozen=True, slots=True)
class TenantContext:
    organization_id: UUID


@dataclass(frozen=True, slots=True)
class ActorContext:
    user_id: UUID
    membership_id: UUID
    organization_id: UUID
    permissions: frozenset[str]
    role_keys: frozenset[str]
    record_scope: RecordScope

    @property
    def tenant(self) -> TenantContext:
        return TenantContext(organization_id=self.organization_id)

    def require(self, permission: str) -> None:
        if "*" not in self.permissions and permission not in self.permissions:
            from fastapi import HTTPException, status

            raise HTTPException(status.HTTP_403_FORBIDDEN, "Permission denied")

    def can_access_assigned_record(self, responsible_membership_id: UUID | None) -> bool:
        return self.record_scope == RecordScope.ALL or (
            responsible_membership_id is not None
            and responsible_membership_id == self.membership_id
        )
