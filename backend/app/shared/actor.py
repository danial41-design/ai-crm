"""Turning a membership row into the authority it carries.

One function, used by both paths that produce an :class:`ActorContext`: HTTP
authentication in ``api/deps.py`` and the background worker in
``modules/automations/principal.py``. They derive permissions the same way
because they call the same code — a second, laxer path to authority is exactly
the kind of thing that stops matching after a change like "roles can now be
switched off".

The caller supplies a membership with ``roles`` (and each role's ``permissions``)
already loaded; both relationships are ``lazy="selectin"``, so that costs one
query per collection rather than one per row.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, or_, true

from app.core.context import ActorContext
from app.core.permissions import resolve_record_scope
from app.models import OrganizationMembership
from app.modules.access.catalog import allowed_menu


def branch_clause(actor: ActorContext, column: ColumnElement[str | None]) -> ColumnElement[bool]:
    """Narrow a query to the branches this member works in.

    The role decides what a member may do; the branches decide which records they
    may do it to. This is the second half, and it is ``AND``-ed onto whatever the
    request already asked for — a member narrowed to Астана who filters for
    Шымкент gets an empty list rather than somebody else's data.

    A member with no branches chosen is not narrowed at all, which is also the
    state of every member in an organization that has no branches.
    """
    if not actor.branch_ids:
        return true()
    # A record with no branch belongs to the organization rather than to one of
    # its locations, so hiding it from narrowed members would hide it from
    # everyone who has ever been assigned a branch.
    return or_(column.is_(None), column.in_(sorted(actor.branch_ids)))


def actor_from_membership(membership: OrganizationMembership) -> ActorContext:
    # A deactivated role grants nothing. It is the switch an administrator
    # reaches for to suspend a whole role without unpicking who holds it, so
    # honouring it anywhere but here would make the switch decorative.
    roles = [role for role in membership.roles if role.is_active]
    permissions = frozenset(
        permission.key for role in roles for permission in role.permissions
    )
    # The union across the member's roles: holding two roles opens the sections
    # either of them opens, the same way it grants the rights either of them
    # grants. `allowed_menu` then intersects that with what the permissions
    # already allow, so a section can be narrowed away but never added.
    chosen: list[str] = []
    for role in roles:
        chosen.extend(role.menu_items or [])
    profile = membership.profile or {}
    role_keys = frozenset(role.key for role in roles)
    return ActorContext(
        user_id=membership.user_id,
        membership_id=membership.id,
        organization_id=membership.organization_id,
        permissions=permissions,
        role_keys=role_keys,
        record_scope=resolve_record_scope(
            permissions, max((role.rank for role in roles), default=0), role_keys
        ),
        sections=frozenset(allowed_menu(permissions, chosen)),
        branch_ids=frozenset(str(item) for item in (profile.get("branch_ids") or [])),
    )
