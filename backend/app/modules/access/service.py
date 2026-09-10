"""«Доступ в CRM»: people, roles and what each may do.

Deliberately thin over what already exists. Memberships keep their own service
(`modules/memberships`) — including the last-owner guards — and this module adds
the listing, the role management and the password handling that had no home,
then routes the rest straight through. Duplicating the membership rules here
would mean two places to keep the "cannot remove the last owner" check correct.
"""

from __future__ import annotations

import re
import secrets
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, String, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.context import ActorContext
from app.core.security import hash_password
from app.models import (
    MembershipStatus,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.modules.access.catalog import (
    CATALOG_KEYS,
    MENU_KEYS,
    TEMPLATE_KEYS,
    expand,
    has_admin_access,
)
from app.shared.audit import add_audit

MAX_PAGE_SIZE = 100

#: Characters a generated password is drawn from. No `l`, `I`, `0` or `O`: the
#: password is read off a screen and typed by a person, and a pair that looks
#: alike is a support call.
_ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_DIGITS = re.compile(r"\D+")


def generate_password(length: int = 14) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def normalize_phone(raw: str | None) -> str | None:
    """`8 701…`, `7 701…` and `+7 (701) …` are one number written three ways."""
    if not raw or not raw.strip():
        return None
    trimmed = raw.strip()
    digits = _DIGITS.sub("", trimmed)
    if len(digits) == 11 and digits[0] in {"7", "8"}:
        return f"+7{digits[1:]}"
    if len(digits) == 10 and digits.startswith("7"):
        return f"+7{digits}"
    return trimmed


# --- users -------------------------------------------------------------------


def _serialize_user(membership: OrganizationMembership) -> dict[str, Any]:
    profile = membership.profile or {}
    return {
        "membership_id": str(membership.id),
        "user_id": str(membership.user_id),
        "email": membership.user.email,
        "full_name": membership.user.full_name,
        "status": membership.status.value,
        "is_active_user": membership.user.is_active,
        "last_login_at": (
            membership.user.last_login_at.isoformat() if membership.user.last_login_at else None
        ),
        "gender": profile.get("gender"),
        "phone": profile.get("phone"),
        "branch_ids": list(profile.get("branch_ids") or []),
        "roles": [
            {"id": str(role.id), "key": role.key, "name": role.name, "rank": role.rank}
            for role in membership.roles
        ],
    }


def _scoped_users(actor: ActorContext) -> Select[tuple[OrganizationMembership]]:
    return (
        select(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.organization_id == actor.organization_id)
        .options(
            selectinload(OrganizationMembership.user),
            selectinload(OrganizationMembership.roles),
        )
    )


async def list_users(
    session: AsyncSession,
    actor: ActorContext,
    *,
    query: str | None = None,
    page: int = 1,
    page_size: int = 20,
    status_filter: str | None = None,
    role_key: str | None = None,
    branch_id: str | None = None,
) -> dict[str, Any]:
    actor.require("users.read")
    size = max(1, min(int(page_size), MAX_PAGE_SIZE))
    number = max(1, int(page))

    def narrow(statement: Select[Any]) -> Select[Any]:
        if query:
            trimmed = query.strip()
            needle = f"%{trimmed}%"
            terms = [User.full_name.ilike(needle), User.email.ilike(needle)]
            digits = _DIGITS.sub("", trimmed)
            # A phone is searchable too, and it lives in the membership's profile
            # blob rather than in a column. Matched against the rendered JSON,
            # which is portable where a JSON path operator is not -- and gated on
            # a run of digits long enough that it cannot collide with a branch id
            # sitting in the same blob.
            if len(digits) >= 5:
                terms.append(func.cast(OrganizationMembership.profile, String).like(f"%{digits[-10:]}%"))
            statement = statement.where(or_(*terms))
        if status_filter:
            statement = statement.where(
                OrganizationMembership.status == MembershipStatus(status_filter)
            )
        if role_key:
            statement = statement.where(
                select(UserRole.role_id)
                .join(Role, Role.id == UserRole.role_id)
                .where(
                    UserRole.membership_id == OrganizationMembership.id,
                    Role.key == role_key.upper(),
                )
                .exists()
            )
        return statement

    total = int(
        await session.scalar(
            narrow(
                select(func.count())
                .select_from(OrganizationMembership)
                .join(User, User.id == OrganizationMembership.user_id)
                .where(OrganizationMembership.organization_id == actor.organization_id)
            )
        )
        or 0
    )
    rows = list(
        (
            await session.execute(
                narrow(_scoped_users(actor))
                # `id` breaks ties so paging is stable when two people share a name.
                .order_by(User.full_name, OrganizationMembership.id)
                .offset((number - 1) * size)
                .limit(size)
            )
        )
        .scalars()
        .unique()
    )
    items = [_serialize_user(row) for row in rows]
    if branch_id:
        # Branch membership lives in the profile blob, which SQL cannot filter
        # portably; the page is at most 100 rows, so it is filtered here.
        items = [item for item in items if branch_id in item["branch_ids"]]
    return {"items": items, "total": total, "page": number, "page_size": size}


async def _load_membership(
    session: AsyncSession, actor: ActorContext, membership_id: UUID
) -> OrganizationMembership:
    membership = (
        await session.execute(_scoped_users(actor).where(OrganizationMembership.id == membership_id))
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Сотрудник не найден")
    return membership


def _actor_rank(actor: ActorContext, roles: list[Role]) -> int:
    if "*" in actor.permissions:
        return 10_000
    return max((role.rank for role in roles), default=0)


async def _my_roles(session: AsyncSession, actor: ActorContext) -> list[Role]:
    membership = await _load_membership(session, actor, actor.membership_id)
    return list(membership.roles)


async def _resolve_roles(
    session: AsyncSession, actor: ActorContext, role_ids: list[UUID]
) -> list[Role]:
    """Roles of this organization only, and none above the caller's own rank.

    Without the rank check a manager could hand themselves an owner-equivalent
    role — the frontend hiding the option is not a control.
    """
    if not role_ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Выберите роль")
    roles = list(
        (
            await session.execute(
                select(Role).where(
                    Role.organization_id == actor.organization_id, Role.id.in_(role_ids)
                )
            )
        ).scalars()
    )
    if len(roles) != len(set(role_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Роль не найдена")
    ceiling = _actor_rank(actor, await _my_roles(session, actor))
    too_senior = [role for role in roles if role.rank > ceiling]
    if too_senior:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Нельзя назначить роль выше своей: {too_senior[0].name}",
        )
    return roles


async def create_user(
    session: AsyncSession, actor: ActorContext, data: Any
) -> dict[str, Any]:
    actor.require("users.invite")
    email = data.email.strip().lower()
    roles = await _resolve_roles(session, actor, data.role_ids)

    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is not None:
        already = (
            await session.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == actor.organization_id,
                    OrganizationMembership.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if already is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Сотрудник с таким e-mail уже есть в организации"
            )
    password = data.password or generate_password()
    if user is None:
        user = User(
            email=email,
            full_name=data.full_name.strip(),
            password_hash=hash_password(password),
            is_active=True,
        )
        session.add(user)
        await session.flush()

    membership = OrganizationMembership(
        organization_id=actor.organization_id,
        user_id=user.id,
        status=MembershipStatus(data.status),
        profile={
            "gender": data.gender,
            "phone": normalize_phone(data.phone),
            "branch_ids": data.branch_ids,
        },
    )
    session.add(membership)
    await session.flush()
    session.add_all(UserRole(membership_id=membership.id, role_id=role.id) for role in roles)
    add_audit(
        session,
        actor,
        action="access.user.create",
        entity_type="membership",
        entity_id=membership.id,
        old_values=None,
        new_values={"email": email, "roles": [role.key for role in roles]},
        reason="Создан сотрудник",
    )
    await session.commit()
    membership = await _load_membership(session, actor, membership.id)
    # The generated password is returned once, on creation, and never stored in
    # readable form — the caller has to show it now or reset it later.
    return {**_serialize_user(membership), "generated_password": None if data.password else password}


async def update_user(
    session: AsyncSession, actor: ActorContext, membership_id: UUID, data: Any
) -> dict[str, Any]:
    actor.require("users.update")
    membership = await _load_membership(session, actor, membership_id)
    changes = data.model_dump(exclude_unset=True)
    old = _serialize_user(membership)

    if _actor_rank(actor, list(membership.roles)) > _actor_rank(
        actor, await _my_roles(session, actor)
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Нельзя изменять сотрудника выше своей роли")

    if "role_ids" in changes and changes["role_ids"] is not None:
        roles = await _resolve_roles(session, actor, changes["role_ids"])
        await _assert_admin_access_survives(
            session, actor, membership_roles={membership.id: [role.id for role in roles]}
        )
        membership.roles = roles

    if changes.get("status") is not None:
        leaving = changes["status"] != MembershipStatus.ACTIVE.value
        if leaving and membership.id == actor.membership_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Нельзя отключить самого себя")
        if leaving:
            await _assert_admin_access_survives(
                session, actor, membership_status={membership.id: MembershipStatus.DISABLED}
            )
        membership.status = MembershipStatus(changes["status"])

    if changes.get("full_name"):
        membership.user.full_name = changes["full_name"].strip()
    if changes.get("email"):
        email = changes["email"].strip().lower()
        if email != membership.user.email:
            taken = (
                await session.execute(select(User.id).where(User.email == email))
            ).scalar_one_or_none()
            if taken is not None:
                raise HTTPException(status.HTTP_409_CONFLICT, "Этот e-mail уже занят")
            membership.user.email = email
    if changes.get("password"):
        membership.user.password_hash = hash_password(changes["password"])

    profile = dict(membership.profile or {})
    for field in ("gender", "phone", "branch_ids"):
        if field in changes:
            profile[field] = normalize_phone(changes[field]) if field == "phone" else changes[field]
    membership.profile = profile

    add_audit(
        session,
        actor,
        action="access.user.update",
        entity_type="membership",
        entity_id=membership.id,
        old_values=old,
        new_values={key: value for key, value in changes.items() if key != "password"},
        reason="Изменён сотрудник",
    )
    await session.commit()
    return _serialize_user(await _load_membership(session, actor, membership_id))


async def reset_password(
    session: AsyncSession, actor: ActorContext, membership_id: UUID, password: str | None
) -> dict[str, str]:
    actor.require("users.update")
    membership = await _load_membership(session, actor, membership_id)
    issued = password or generate_password()
    membership.user.password_hash = hash_password(issued)
    add_audit(
        session,
        actor,
        action="access.user.reset_password",
        entity_type="membership",
        entity_id=membership.id,
        old_values=None,
        # The password itself is never written to the audit trail.
        new_values={"email": membership.user.email},
        reason="Сброшен пароль",
    )
    await session.commit()
    return {"password": issued}


LOCKOUT = (
    "После этого изменения в организации не останется ни одного активного "
    "сотрудника, который может управлять пользователями и ролями. "
    "Сначала передайте административный доступ другому пользователю."
)


async def _access_snapshot(
    session: AsyncSession, actor: ActorContext
) -> tuple[dict[UUID, bool], dict[UUID, set[str]], dict[UUID, tuple[MembershipStatus, list[UUID]]]]:
    """The organization's access, read from the join tables as they stand now.

    Three queries, deliberately not the mapped collections. This runs
    mid-transaction, after earlier steps have already written; a collection loaded
    before those writes would still describe the state the caller is trying to
    leave behind, and a check built on it would pass on the strength of rights
    that no longer exist.
    """
    rows = await session.execute(
        select(Role.id, Role.is_active).where(Role.organization_id == actor.organization_id)
    )
    active_by_role = {role_id: is_active for role_id, is_active in rows}

    rows = await session.execute(
        select(RolePermission.role_id, Permission.key)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .join(Role, Role.id == RolePermission.role_id)
        .where(Role.organization_id == actor.organization_id)
    )
    stored: dict[UUID, set[str]] = {}
    for role_id, key in rows:
        stored.setdefault(role_id, set()).add(key)

    rows = await session.execute(
        select(OrganizationMembership.id, OrganizationMembership.status, UserRole.role_id)
        .outerjoin(UserRole, UserRole.membership_id == OrganizationMembership.id)
        .where(OrganizationMembership.organization_id == actor.organization_id)
    )
    held: dict[UUID, tuple[MembershipStatus, list[UUID]]] = {}
    for membership_id, membership_state, role_id in rows:
        entry = held.setdefault(membership_id, (membership_state, []))
        if role_id is not None:
            entry[1].append(role_id)

    return active_by_role, stored, held


def _anyone_can_administer(
    active_by_role: dict[UUID, bool],
    stored: dict[UUID, set[str]],
    held: dict[UUID, tuple[MembershipStatus, list[UUID]]],
    *,
    roles_removed: frozenset[UUID] = frozenset(),
    role_permissions: dict[UUID, set[str]] | None = None,
    role_active: dict[UUID, bool] | None = None,
    membership_roles: dict[UUID, list[UUID]] | None = None,
    memberships_removed: frozenset[UUID] = frozenset(),
    membership_status: dict[UUID, MembershipStatus] | None = None,
) -> bool:
    """Would at least one active member still hold administrative rights?

    Asked of the state the organization *would be in*, and counted over people
    rather than over roles. A role that grants administration but that nobody
    holds is not a way back in, which is the distinction the whole guard turns on.
    """
    granted_by_role: dict[UUID, set[str]] = {}
    for role_id, is_active in active_by_role.items():
        if role_id in roles_removed:
            continue
        if not (role_active or {}).get(role_id, is_active):
            continue
        override = (role_permissions or {}).get(role_id)
        granted_by_role[role_id] = set(override) if override is not None else stored.get(role_id, set())

    for membership_id, (membership_state, assigned) in held.items():
        if membership_id in memberships_removed:
            continue
        if (membership_status or {}).get(membership_id, membership_state) != MembershipStatus.ACTIVE:
            continue
        granted: set[str] = set()
        for role_id in (membership_roles or {}).get(membership_id, assigned):
            granted |= granted_by_role.get(role_id, set())
        if has_admin_access(granted):
            return True
    return False


async def _assert_admin_access_survives(
    session: AsyncSession, actor: ActorContext, **projection: Any
) -> None:
    """Refuse a change that would leave nobody able to administer the CRM.

    Deleting «Владелец» is fine as long as somebody else still holds the
    administrative rights; keeping it is not enough if its last holder was just
    disabled. That is the whole reason no role is permanently undeletable: what an
    organization must not lose is the capability, so the capability is what gets
    counted — never a role's name.
    """
    snapshot = await _access_snapshot(session, actor)
    if not _anyone_can_administer(*snapshot, **projection):
        raise HTTPException(status.HTTP_409_CONFLICT, LOCKOUT)


async def delete_user(
    session: AsyncSession, actor: ActorContext, membership_id: UUID
) -> dict[str, Any]:
    actor.require("users.remove")
    if membership_id == actor.membership_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Нельзя удалить самого себя")
    membership = await _load_membership(session, actor, membership_id)
    await _assert_admin_access_survives(
        session, actor, memberships_removed=frozenset({membership.id})
    )
    add_audit(
        session,
        actor,
        action="access.user.delete",
        entity_type="membership",
        entity_id=membership.id,
        old_values=_serialize_user(membership),
        new_values=None,
        reason="Удалён сотрудник",
    )
    await session.delete(membership)
    await session.commit()
    return {"membership_id": str(membership_id), "deleted": True}


# --- roles -------------------------------------------------------------------


async def _role_user_counts(session: AsyncSession, actor: ActorContext) -> dict[UUID, int]:
    rows = await session.execute(
        select(UserRole.role_id, func.count(UserRole.membership_id))
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.organization_id == actor.organization_id)
        .group_by(UserRole.role_id)
    )
    return {role_id: int(count) for role_id, count in rows}


def _serialize_role(role: Role, users: int, *, removable: bool = True) -> dict[str, Any]:
    keys = sorted(permission.key for permission in role.permissions)
    wildcard = "*" in keys
    return {
        "id": str(role.id),
        "key": role.key,
        "name": role.name,
        "rank": role.rank,
        # Where the role came from, shown as «Стандартная». It confers no
        # immutability: a bootstrapped role is edited and deleted like any other.
        "is_system": role.is_system,
        "is_active": role.is_active,
        "template": role.template,
        "menu_items": list(role.menu_items or []),
        "permissions": keys,
        # A wildcard role holds every right there is; counting the row would
        # report "1 право" for the owner, which is exactly backwards.
        "permission_count": len(CATALOG_KEYS) if wildcard else len(keys),
        "is_full_access": wildcard,
        "users": users,
        # Whether the organization would still have somebody able to administer
        # it without this role. False marks the one role the guards will refuse
        # to remove or narrow, so the editor can warn before the save rather than
        # letting a 409 be the first the administrator hears of it.
        "removable": removable,
    }


async def list_roles(session: AsyncSession, actor: ActorContext) -> list[dict[str, Any]]:
    actor.require("roles.read")
    counts = await _role_user_counts(session, actor)
    roles = list(
        (
            await session.execute(
                select(Role)
                .where(Role.organization_id == actor.organization_id)
                .order_by(Role.rank.desc(), Role.name)
            )
        )
        .scalars()
        .unique()
    )
    # One snapshot for the whole list rather than one query per row: the answer
    # for every role is read out of the same three tables.
    snapshot = await _access_snapshot(session, actor)
    return [
        _serialize_role(
            role,
            counts.get(role.id, 0),
            removable=_anyone_can_administer(*snapshot, roles_removed=frozenset({role.id})),
        )
        for role in roles
    ]


async def _load_role(session: AsyncSession, actor: ActorContext, role_id: UUID) -> Role:
    role = (
        await session.execute(
            select(Role).where(Role.id == role_id, Role.organization_id == actor.organization_id)
        )
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Роль не найдена")
    return role


async def _apply_permissions(session: AsyncSession, role: Role, keys: list[str]) -> None:
    """Replace a role's permissions, adding whatever the choice implies."""
    unknown = set(keys) - CATALOG_KEYS
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Неизвестные права: {sorted(unknown)}"
        )
    resolved = expand(set(keys))
    rows = list(
        (await session.execute(select(Permission).where(Permission.key.in_(resolved)))).scalars()
    )
    found = {permission.key for permission in rows}
    missing = resolved - found
    if missing:
        # The catalogue is seeded at registration; a key added in a later release
        # may not have a row yet.
        new_rows = [Permission(key=key, description=f"Permission: {key}") for key in sorted(missing)]
        session.add_all(new_rows)
        await session.flush()
        rows.extend(new_rows)
    await session.execute(RolePermission.__table__.delete().where(RolePermission.role_id == role.id))
    session.add_all(
        RolePermission(role_id=role.id, permission_id=permission.id) for permission in rows
    )
    await session.flush()
    # The link rows were rewritten underneath the mapped collection, which knows
    # nothing about it. Without this the role goes on reporting the permissions it
    # held before the edit -- to the response, and to anything else in this
    # transaction that asks.
    await session.refresh(role, ["permissions"])


def _check_rank(actor: ActorContext, my_rank: int, rank: int) -> None:
    if rank > my_rank:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Нельзя создать роль выше собственного уровня доступа"
        )


def _check_menu(menu_items: list[str]) -> list[str]:
    unknown = set(menu_items) - MENU_KEYS
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Неизвестные разделы: {sorted(unknown)}"
        )
    return menu_items


def _check_template(template: str | None) -> str | None:
    if template is not None and template not in TEMPLATE_KEYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Неизвестный шаблон: {template}")
    return template


#: Cyrillic to Latin, so a role named in Russian gets a key that reads like its
#: name. Without this every such role slugs down to "ROLE", then "ROLE_2" — the
#: key is shown under the name in the table and used to filter by role, so a
#: column of identical placeholders is worse than no key at all. Deliberately a
#: plain table rather than a transliteration library: this needs to be stable
#: forever, not linguistically ideal, because the key is stored.
_TRANSLIT = {
    "А": "A", "Б": "B", "В": "V", "Г": "G", "Д": "D", "Е": "E", "Ё": "E", "Ж": "ZH",
    "З": "Z", "И": "I", "Й": "I", "К": "K", "Л": "L", "М": "M", "Н": "N", "О": "O",
    "П": "P", "Р": "R", "С": "S", "Т": "T", "У": "U", "Ф": "F", "Х": "H", "Ц": "TS",
    "Ч": "CH", "Ш": "SH", "Щ": "SCH", "Ъ": "", "Ы": "Y", "Ь": "", "Э": "E", "Ю": "YU",
    "Я": "YA",
    # Kazakh letters, since the product ships in Kazakhstan.
    "Ә": "A", "Ғ": "G", "Қ": "Q", "Ң": "NG", "Ө": "O", "Ұ": "U", "Ү": "U", "Һ": "H",
    "І": "I",
}


def _slug(name: str, taken: set[str]) -> str:
    upper = "".join(_TRANSLIT.get(letter, letter) for letter in name.upper())
    base = re.sub(r"[^A-Z0-9]+", "_", upper).strip("_")[:48] or "ROLE"
    candidate = base
    suffix = 2
    while candidate in taken:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


async def _existing_keys(session: AsyncSession, actor: ActorContext) -> set[str]:
    rows = await session.execute(
        select(Role.key).where(Role.organization_id == actor.organization_id)
    )
    return {row for (row,) in rows}


async def create_role(session: AsyncSession, actor: ActorContext, data: Any) -> dict[str, Any]:
    actor.require("roles.manage")
    my_rank = _actor_rank(actor, await _my_roles(session, actor))
    _check_rank(actor, my_rank, data.rank)
    role = Role(
        organization_id=actor.organization_id,
        key=_slug(data.name, await _existing_keys(session, actor)),
        name=data.name.strip(),
        rank=data.rank,
        is_system=False,
        is_active=data.is_active,
        template=_check_template(data.template),
        menu_items=_check_menu(data.menu_items),
    )
    session.add(role)
    await session.flush()
    await _apply_permissions(session, role, data.permissions)
    add_audit(
        session,
        actor,
        action="access.role.create",
        entity_type="role",
        entity_id=role.id,
        old_values=None,
        new_values={"name": role.name, "rank": role.rank, "permissions": data.permissions},
        reason="Создана роль",
    )
    await session.commit()
    return _serialize_role(await _load_role(session, actor, role.id), 0)


async def update_role(
    session: AsyncSession, actor: ActorContext, role_id: UUID, data: Any
) -> dict[str, Any]:
    actor.require("roles.manage")
    role = await _load_role(session, actor, role_id)
    my_rank = _actor_rank(actor, await _my_roles(session, actor))
    _check_rank(actor, my_rank, role.rank)
    changes = data.model_dump(exclude_unset=True)
    counts = await _role_user_counts(session, actor)
    old = _serialize_role(role, counts.get(role.id, 0))

    # Every role is editable, «Владелец» included. What replaces the old blanket
    # refusal is a narrower and truer one: the change is rejected only when it
    # would actually strand the organization, which is checked against the rights
    # that would remain rather than against the name of the role holding them.
    if "rank" in changes and changes["rank"] is not None:
        _check_rank(actor, my_rank, changes["rank"])
        role.rank = changes["rank"]
    if changes.get("name"):
        role.name = changes["name"].strip()
    if "template" in changes:
        role.template = _check_template(changes["template"])
    if "is_active" in changes and changes["is_active"] is not None:
        if not changes["is_active"]:
            await _assert_admin_access_survives(session, actor, role_active={role.id: False})
        role.is_active = changes["is_active"]
    if "menu_items" in changes and changes["menu_items"] is not None:
        role.menu_items = _check_menu(changes["menu_items"])
    if "permissions" in changes and changes["permissions"] is not None:
        # Checked against what the role would hold *after* the edit, so narrowing
        # the last administrative role is refused while narrowing any other is
        # allowed — including narrowing «Владелец» once somebody else can
        # administer the CRM.
        await _assert_admin_access_survives(
            session, actor, role_permissions={role.id: expand(set(changes["permissions"]))}
        )
        await _apply_permissions(session, role, changes["permissions"])

    add_audit(
        session,
        actor,
        action="access.role.update",
        entity_type="role",
        entity_id=role.id,
        old_values=old,
        new_values=changes,
        reason="Изменена роль",
    )
    await session.commit()
    return _serialize_role(await _load_role(session, actor, role_id), counts.get(role_id, 0))


async def copy_role(session: AsyncSession, actor: ActorContext, role_id: UUID) -> dict[str, Any]:
    """A full duplicate: sections, rights, level and the preset it came from.

    The copy is a separate role from the first moment — editing it never touches
    the original, which is what makes copying the safe way to try a change to a
    role people are already working under.
    """
    actor.require("roles.manage")
    source = await _load_role(session, actor, role_id)
    my_rank = _actor_rank(actor, await _my_roles(session, actor))
    _check_rank(actor, my_rank, source.rank)
    keys = [permission.key for permission in source.permissions if permission.key != "*"]
    if not keys and any(permission.key == "*" for permission in source.permissions):
        # Copying the owner produces a role with every *nameable* right rather
        # than the wildcard, so the copy can actually be narrowed afterwards.
        keys = sorted(CATALOG_KEYS)
    name = f"{source.name} — копия"[:120]
    role = Role(
        organization_id=actor.organization_id,
        key=_slug(name, await _existing_keys(session, actor)),
        name=name,
        rank=max(1, min(source.rank, my_rank)),
        is_system=False,
        is_active=True,
        template=source.template,
        menu_items=list(source.menu_items or []),
    )
    session.add(role)
    await session.flush()
    await _apply_permissions(session, role, keys)
    add_audit(
        session,
        actor,
        action="access.role.copy",
        entity_type="role",
        entity_id=role.id,
        old_values={"source": source.key},
        new_values={"name": role.name},
        reason="Скопирована роль",
    )
    await session.commit()
    return _serialize_role(await _load_role(session, actor, role.id), 0)


async def delete_role(
    session: AsyncSession,
    actor: ActorContext,
    role_id: UUID,
    reassign_to: UUID | None = None,
) -> dict[str, Any]:
    """Delete a role, moving anyone who holds it to another one first.

    Any role may go, the bootstrapped four included. Two things are checked
    instead of the old "is it standard" question:

    * nobody is left without a role — a membership with none is a person who can
      sign in and see nothing, so a role still in use may only be deleted
      together with the role its holders move to;
    * somebody is left who can administer the CRM.

    One transaction. Every step below runs on the same session and nothing is
    committed until all of them have passed, so a refusal at the last check
    leaves the reassignment undone rather than half-applied.
    """
    actor.require("roles.manage")
    role = await _load_role(session, actor, role_id)
    _check_rank(actor, _actor_rank(actor, await _my_roles(session, actor)), role.rank)

    holders = list(
        (
            await session.execute(
                _scoped_users(actor)
                .join(UserRole, UserRole.membership_id == OrganizationMembership.id)
                .where(UserRole.role_id == role.id)
            )
        )
        .scalars()
        .unique()
    )

    replacement: Role | None = None
    if reassign_to is not None:
        # Validated whenever it is sent, not only when it turns out to be needed.
        # Ignoring an unusable target because the role happened to have nobody on
        # it would answer 200 to a request that asked for something impossible,
        # and the caller would have no way to tell the two outcomes apart.
        if reassign_to == role_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Нельзя назначить удаляемую роль"
            )
        # Through the same resolver as handing a role out by name, so the tenant
        # check and the "not above your own level" rule are written once.
        replacement = (await _resolve_roles(session, actor, [reassign_to]))[0]
    if holders and replacement is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Роль назначена сотрудникам ({len(holders)}). "
            "Выберите роль, которую им назначить вместо неё.",
        )

    projected = {
        membership.id: [item.id for item in membership.roles if item.id != role.id]
        + ([replacement.id] if replacement and replacement.id not in
           {item.id for item in membership.roles} else [])
        for membership in holders
    }
    await _assert_admin_access_survives(
        session,
        actor,
        roles_removed=frozenset({role.id}),
        membership_roles=projected,
    )

    for membership in holders:
        assert replacement is not None
        held = {item.id for item in membership.roles}
        # Deleting the role cascades its `user_roles` rows away, so only the new
        # link has to be written -- and only for somebody who does not hold it,
        # because the pair is the primary key.
        if replacement.id not in held:
            session.add(UserRole(membership_id=membership.id, role_id=replacement.id))

    add_audit(
        session,
        actor,
        action="access.role.delete",
        entity_type="role",
        entity_id=role.id,
        old_values=_serialize_role(role, len(holders)),
        new_values=(
            {"reassigned_to": replacement.key, "memberships": len(holders)} if replacement else None
        ),
        reason="Удалена роль",
    )
    await session.delete(role)
    await session.commit()
    # Their mapped `roles` still lists the role that has just gone. Expired after
    # the commit rather than before it: doing this mid-transaction makes the flush
    # reload the collection from inside its own cascade handling, which is
    # synchronous and therefore has no place to await the query from.
    for membership in holders:
        session.expire(membership, ["roles"])
    return {
        "role_id": str(role_id),
        "deleted": True,
        "reassigned": len(holders),
        "reassigned_to": str(replacement.id) if replacement else None,
    }
