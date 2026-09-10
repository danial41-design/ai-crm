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
    #: Sections this member may open, by menu key. The administrator's narrowing
    #: on top of what the permissions already allow, computed once at
    #: authentication so the rail and the API cannot disagree.
    sections: frozenset[str] = frozenset()
    #: External branch ids this member works in. Empty means every branch: it is
    #: the state of a member nobody has narrowed, and of every organization that
    #: has no branches at all.
    branch_ids: frozenset[str] = frozenset()

    @property
    def tenant(self) -> TenantContext:
        return TenantContext(organization_id=self.organization_id)

    def require(self, permission: str) -> None:
        if "*" not in self.permissions and permission not in self.permissions:
            from fastapi import HTTPException, status

            raise HTTPException(status.HTTP_403_FORBIDDEN, "Permission denied")

    def require_section(self, *keys: str) -> None:
        """Refuse a section the member's roles do not open.

        Separate from :meth:`require` because the two answer different questions:
        a permission says what may be done with the data, a section says whether
        this part of the workspace is theirs at all. Hiding the entry in the rail
        without this check would leave the section one typed URL away.
        """
        if not any(key in self.sections for key in keys):
            from fastapi import HTTPException, status

            raise HTTPException(status.HTTP_403_FORBIDDEN, "Раздел недоступен")

    def allows_branch(self, branch_id: str | None) -> bool:
        """Whether a record belonging to this branch is in the member's scope.

        A record with no branch is visible to everyone: it belongs to the
        organization rather than to one of its locations, and hiding it from
        members who have been narrowed to a branch would hide it from everyone.
        """
        return not self.branch_ids or branch_id is None or branch_id in self.branch_ids

    def can_access_assigned_record(self, responsible_membership_id: UUID | None) -> bool:
        return self.record_scope == RecordScope.ALL or (
            responsible_membership_id is not None
            and responsible_membership_id == self.membership_id
        )
