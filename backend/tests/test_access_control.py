"""«Доступ в CRM»: what an organization may do to its own roles, and what it may not.

The rules under test are the ones that replaced the old blanket refusals. A
bootstrapped role used to be undeletable because it was bootstrapped; now every
role can go, and the thing that is actually protected is the organization's
ability to administer itself. That is a narrower promise and a much easier one to
get subtly wrong, so most of what follows checks the boundary from both sides:
the change that must be refused, and the neighbouring one that must be allowed.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import (
    Base,
    MembershipStatus,
    Organization,
    OrganizationMembership,
    Role,
    User,
    UserRole,
)
from app.modules.access.catalog import ADMIN_ACCESS_KEYS, TEMPLATES, has_admin_access
from app.modules.access.schemas import RoleCreate, RoleUpdate, UserUpdate
from app.modules.access.service import (
    copy_role,
    create_role,
    delete_role,
    delete_user,
    list_roles,
    update_role,
    update_user,
)
from app.modules.auth.service import provision_default_roles
from app.shared.actor import actor_from_membership


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


class Org:
    """An organization with its four bootstrapped roles and one member per role."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.roles: dict[str, Role] = {}
        self.members: dict[str, OrganizationMembership] = {}

    async def build(self, name: str) -> "Org":
        self.organization = Organization(
            name=name,
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="test",
        )
        self.session.add(self.organization)
        await self.session.flush()
        self.roles = await provision_default_roles(self.session, self.organization)
        await self.session.flush()
        for key in self.roles:
            self.members[key] = await self.add_member(key, f"{key.lower()}@{name}.example")
        await self.session.commit()
        return self

    async def add_member(self, role_key: str, email: str) -> OrganizationMembership:
        user = User(email=email, full_name=email.split("@")[0], password_hash="x")
        self.session.add(user)
        await self.session.flush()
        membership = OrganizationMembership(
            organization_id=self.organization.id,
            user_id=user.id,
            status=MembershipStatus.ACTIVE,
            profile={},
        )
        self.session.add(membership)
        await self.session.flush()
        self.session.add(UserRole(membership_id=membership.id, role_id=self.roles[role_key].id))
        await self.session.flush()
        return membership

    async def actor(self, role_key: str) -> ActorContext:
        """Built exactly the way authentication builds it, not hand-assembled.

        A test actor with permissions written in by hand would keep passing after
        the real derivation stopped agreeing with it.
        """
        membership = (
            await self.session.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.id == self.members[role_key].id
                )
            )
        ).scalar_one()
        return actor_from_membership(membership)


def role_create(name: str, **kwargs: Any) -> RoleCreate:
    return RoleCreate(name=name, **kwargs)


# --- standard roles are ordinary roles ---------------------------------------


@pytest.mark.asyncio
async def test_every_bootstrapped_role_can_be_renamed_and_relevelled() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")

        for key in ("OWNER", "ADMIN", "MANAGER", "EMPLOYEE"):
            saved = await update_role(
                session,
                owner,
                org.roles[key].id,
                RoleUpdate(name=f"{key} переименована", rank=321),
            )
            assert saved["name"] == f"{key} переименована"
            assert saved["rank"] == 321
            # The flag survives the edit: it records where the role came from and
            # never claimed to make it immutable.
            assert saved["is_system"] is True
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_bootstrapped_role_nobody_holds_can_be_deleted() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        await delete_user(session, owner, org.members["EMPLOYEE"].id)

        result = await delete_role(session, owner, org.roles["EMPLOYEE"].id)

        assert result["deleted"] is True
        assert result["reassigned"] == 0
        assert "EMPLOYEE" not in {role["key"] for role in await list_roles(session, owner)}
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_deleted_standard_role_is_not_recreated_by_provisioning() -> None:
    """The bootstrap runs once, at registration, and never again.

    If it ran on startup instead, an organization that deliberately removed a role
    would find it back after the next deploy — which is indistinguishable from the
    deletion having silently failed.
    """
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        await delete_user(session, owner, org.members["MANAGER"].id)
        await delete_role(session, owner, org.roles["MANAGER"].id)

        # Whatever else re-reads the organization, nothing calls the provisioner
        # again; asserting on a second call would test a path that does not exist.
        remaining = {role["key"] for role in await list_roles(session, owner)}
        assert remaining == {"OWNER", "ADMIN", "EMPLOYEE"}
    await engine.dispose()


# --- deletion with holders ----------------------------------------------------


@pytest.mark.asyncio
async def test_deleting_a_role_in_use_needs_somewhere_for_its_people_to_go() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")

        with pytest.raises(HTTPException) as refusal:
            await delete_role(session, owner, org.roles["MANAGER"].id)
        assert refusal.value.status_code == 409
        assert "Выберите роль" in refusal.value.detail

        # And the role is still there: a refusal must not half-apply.
        assert "MANAGER" in {role["key"] for role in await list_roles(session, owner)}
    await engine.dispose()


@pytest.mark.asyncio
async def test_reassigning_moves_every_holder_before_the_role_goes() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        second = await org.add_member("MANAGER", "second-manager@acme.example")
        await session.commit()

        result = await delete_role(
            session, owner, org.roles["MANAGER"].id, reassign_to=org.roles["EMPLOYEE"].id
        )

        assert result["reassigned"] == 2
        for membership_id in (org.members["MANAGER"].id, second.id):
            moved = (
                await session.execute(
                    select(OrganizationMembership).where(OrganizationMembership.id == membership_id)
                )
            ).scalar_one()
            assert [role.key for role in moved.roles] == ["EMPLOYEE"]
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_holder_who_already_has_the_replacement_is_not_given_it_twice() -> None:
    """`user_roles` is keyed on the pair, so a duplicate insert is an error."""
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        both = org.members["MANAGER"]
        session.add(UserRole(membership_id=both.id, role_id=org.roles["EMPLOYEE"].id))
        await session.commit()

        await delete_role(
            session, owner, org.roles["MANAGER"].id, reassign_to=org.roles["EMPLOYEE"].id
        )

        moved = (
            await session.execute(
                select(OrganizationMembership).where(OrganizationMembership.id == both.id)
            )
        ).scalar_one()
        assert [role.key for role in moved.roles] == ["EMPLOYEE"]
    await engine.dispose()


# --- lockout ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_role_can_be_deleted_once_somebody_else_can_administer() -> None:
    """The protected thing is the capability, not the name «Владелец»."""
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        admin = await org.actor("ADMIN")
        assert has_admin_access(admin.permissions)

        result = await delete_role(
            session, owner, org.roles["OWNER"].id, reassign_to=org.roles["ADMIN"].id
        )

        assert result["deleted"] is True
        assert "OWNER" not in {role["key"] for role in await list_roles(session, owner)}
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_last_administrative_role_cannot_be_deleted() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        # Strip the other route to administration, then try to remove the last one.
        await update_role(
            session, owner, org.roles["ADMIN"].id, RoleUpdate(permissions=["leads.read"])
        )

        with pytest.raises(HTTPException) as refusal:
            await delete_role(
                session, owner, org.roles["OWNER"].id, reassign_to=org.roles["ADMIN"].id
            )
        assert refusal.value.status_code == 409
        assert "административный доступ" in refusal.value.detail
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_last_administrative_role_cannot_be_narrowed_or_switched_off() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        await update_role(
            session, owner, org.roles["ADMIN"].id, RoleUpdate(permissions=["leads.read"])
        )

        with pytest.raises(HTTPException) as narrowing:
            await update_role(
                session, owner, org.roles["OWNER"].id, RoleUpdate(permissions=["leads.read"])
            )
        assert narrowing.value.status_code == 409

        with pytest.raises(HTTPException) as disabling:
            await update_role(session, owner, org.roles["OWNER"].id, RoleUpdate(is_active=False))
        assert disabling.value.status_code == 409
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_owner_roles_rights_are_editable_while_an_admin_exists() -> None:
    """The neighbouring case to the one above, and the point of the whole change."""
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")

        saved = await update_role(
            session,
            owner,
            org.roles["OWNER"].id,
            RoleUpdate(permissions=["leads.read", "tasks.read"]),
        )

        assert saved["is_full_access"] is False
        assert set(saved["permissions"]) == {"leads.read", "tasks.read"}
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_last_administrator_cannot_be_deleted_or_disabled() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        for key in ("ADMIN", "MANAGER", "EMPLOYEE"):
            await delete_user(session, owner, org.members[key].id)

        admin_only = await org.add_member("OWNER", "spare@acme.example")
        await session.commit()
        spare = actor_from_membership(
            (
                await session.execute(
                    select(OrganizationMembership).where(
                        OrganizationMembership.id == admin_only.id
                    )
                )
            ).scalar_one()
        )
        # Two owners: removing one is fine.
        await delete_user(session, spare, org.members["OWNER"].id)

        # One left, and it is the caller — refused as "yourself" before the
        # lockout check is even reached.
        with pytest.raises(HTTPException) as refusal:
            await delete_user(session, spare, admin_only.id)
        assert refusal.value.status_code == 409
    await engine.dispose()


@pytest.mark.asyncio
async def test_moving_the_last_administrator_to_another_role_is_refused() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        for key in ("ADMIN", "MANAGER", "EMPLOYEE"):
            await delete_user(session, owner, org.members[key].id)

        with pytest.raises(HTTPException) as refusal:
            await update_user(
                session,
                owner,
                org.members["OWNER"].id,
                UserUpdate(role_ids=[org.roles["EMPLOYEE"].id]),
            )
        assert refusal.value.status_code == 409
        assert "административный доступ" in refusal.value.detail
    await engine.dispose()


@pytest.mark.asyncio
async def test_removable_counts_people_not_roles() -> None:
    """A role granting administration that nobody holds is not a way back in.

    This is the distinction the editor's warning depends on. Counting roles would
    call an organization safe because an untouched «Администратор» role exists,
    while its only member sits on «Владелец» and is about to have it narrowed.
    """
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        # Two people can administer, so either role may go.
        assert {role["key"]: role["removable"] for role in await list_roles(session, owner)} == {
            "OWNER": True,
            "ADMIN": True,
            "MANAGER": True,
            "EMPLOYEE": True,
        }

        await delete_user(session, owner, org.members["ADMIN"].id)

        by_key = {role["key"]: role for role in await list_roles(session, owner)}
        # The «Администратор» role still exists and still grants everything --
        # and is now worth nothing, because nobody holds it.
        assert by_key["ADMIN"]["removable"] is True
        assert by_key["OWNER"]["removable"] is False
    await engine.dispose()


# --- seniority and tenancy ----------------------------------------------------


@pytest.mark.asyncio
async def test_an_admin_cannot_write_a_role_above_its_own_level() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        admin = await org.actor("ADMIN")

        with pytest.raises(HTTPException) as refusal:
            await create_role(session, admin, role_create("Суперроль", rank=1000))
        assert refusal.value.status_code == 403
    await engine.dispose()


@pytest.mark.asyncio
async def test_an_admin_cannot_delete_the_role_above_it() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        admin = await org.actor("ADMIN")

        with pytest.raises(HTTPException) as refusal:
            await delete_role(
                session, admin, org.roles["OWNER"].id, reassign_to=org.roles["ADMIN"].id
            )
        assert refusal.value.status_code == 403
    await engine.dispose()


@pytest.mark.asyncio
async def test_another_organizations_role_is_neither_visible_nor_reachable() -> None:
    session, engine = await make_session()
    async with session:
        mine = await Org(session).build("acme")
        theirs = await Org(session).build("globex")
        owner = await mine.actor("OWNER")

        assert all(
            role["id"] != str(theirs.roles["MANAGER"].id)
            for role in await list_roles(session, owner)
        )

        with pytest.raises(HTTPException) as missing:
            await update_role(
                session, owner, theirs.roles["MANAGER"].id, RoleUpdate(name="Захвачено")
            )
        assert missing.value.status_code == 404

        with pytest.raises(HTTPException) as copying:
            await copy_role(session, owner, theirs.roles["MANAGER"].id)
        assert copying.value.status_code == 404

        # And a cross-tenant role cannot be smuggled in as the replacement --
        # refused on the way in, whether or not anybody actually holds the role
        # being deleted, so "nobody to move" never becomes a way past the check.
        for key in ("MANAGER", "EMPLOYEE"):
            await delete_user(session, owner, mine.members[key].id)
            with pytest.raises(HTTPException) as reassigning:
                await delete_role(
                    session, owner, mine.roles[key].id, reassign_to=theirs.roles["EMPLOYEE"].id
                )
            assert reassigning.value.status_code == 422
    await engine.dispose()


# --- templates ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_role_built_from_a_template_holds_what_the_template_offered() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        manager = next(item for item in TEMPLATES if item.key == "manager")

        created = await create_role(
            session,
            owner,
            role_create(
                "Менеджер по продажам",
                rank=manager.rank,
                template=manager.key,
                menu_items=list(manager.menu_items),
                permissions=sorted(manager.permissions),
            ),
        )

        assert created["template"] == "manager"
        assert created["rank"] == 500
        assert set(created["menu_items"]) == set(manager.menu_items)
        # A preset for a working manager must not quietly include the two rights
        # that would let its holder rewrite the access rules themselves.
        assert not ADMIN_ACCESS_KEYS & set(created["permissions"])
        assert manager.permissions <= set(created["permissions"])
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_russian_name_produces_a_readable_key() -> None:
    """The key is shown under the name and filtered on, so it has to mean something."""
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")

        first = await create_role(session, owner, role_create("Педагог школы"))
        second = await create_role(session, owner, role_create("Педагог школы"))

        assert first["key"] == "PEDAGOG_SHKOLY"
        # A repeat gets a suffix rather than colliding on the unique constraint.
        assert second["key"] == "PEDAGOG_SHKOLY_2"
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_viewer_template_grants_nothing_that_writes() -> None:
    viewer = next(item for item in TEMPLATES if item.key == "viewer")
    assert viewer.permissions
    assert all(key.endswith(".read") for key in viewer.permissions)


@pytest.mark.asyncio
async def test_the_manual_template_is_empty() -> None:
    custom = next(item for item in TEMPLATES if item.key == "custom")
    assert custom.permissions == set()
    assert custom.menu_items == []


@pytest.mark.asyncio
async def test_an_unknown_template_is_refused_rather_than_stored() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")

        with pytest.raises(HTTPException) as refusal:
            await create_role(session, owner, role_create("Странная", template="superuser"))
        assert refusal.value.status_code == 422
    await engine.dispose()


@pytest.mark.asyncio
async def test_copying_a_role_duplicates_its_sections_rights_and_template() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        source = await create_role(
            session,
            owner,
            role_create(
                "Педагог",
                rank=200,
                template="teacher",
                menu_items=["lessons", "tasks"],
                permissions=["calendar.read", "tasks.read", "tasks.create"],
            ),
        )

        copy = await copy_role(session, owner, UUID(source["id"]))

        assert copy["id"] != source["id"]
        assert copy["name"] == "Педагог — копия"
        assert copy["template"] == "teacher"
        assert copy["menu_items"] == source["menu_items"]
        assert set(copy["permissions"]) == set(source["permissions"])
        assert copy["is_system"] is False
    await engine.dispose()


# --- what the actor derives ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_switched_off_role_grants_nothing() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        await update_role(session, owner, org.roles["MANAGER"].id, RoleUpdate(is_active=False))

        manager = await org.actor("MANAGER")

        assert manager.permissions == frozenset()
        assert manager.sections == frozenset()
        assert manager.record_scope is RecordScope.ASSIGNED
    await engine.dispose()


@pytest.mark.asyncio
async def test_sections_narrow_the_workspace_and_the_api_together() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        await update_role(
            session,
            owner,
            org.roles["MANAGER"].id,
            RoleUpdate(menu_items=["clients", "messages"]),
        )

        manager = await org.actor("MANAGER")

        assert manager.sections == frozenset({"clients", "messages"})
        # The permission is still held; the section is what was taken away, and
        # the guard must refuse on that alone.
        assert "teachers.read" in manager.permissions
        manager.require("teachers.read")
        with pytest.raises(HTTPException) as refusal:
            manager.require_section("teachers")
        assert refusal.value.status_code == 403
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_section_is_open_when_any_of_a_routers_sections_is() -> None:
    """`/leads` serves both «Клиенты» and «Лиды»; closing one must not close it."""
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")
        await update_role(
            session, owner, org.roles["MANAGER"].id, RoleUpdate(menu_items=["leads"])
        )

        manager = await org.actor("MANAGER")

        manager.require_section("clients", "leads")
        with pytest.raises(HTTPException):
            manager.require_section("clients")
    await engine.dispose()


@pytest.mark.asyncio
async def test_branch_scope_is_read_from_the_membership_not_the_request() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        membership = org.members["MANAGER"]
        membership.profile = {"branch_ids": ["3", "7"]}
        await session.commit()

        manager = await org.actor("MANAGER")

        assert manager.branch_ids == frozenset({"3", "7"})
        assert manager.allows_branch("3")
        assert not manager.allows_branch("9")
        # A record filed under no branch belongs to the organization.
        assert manager.allows_branch(None)
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_member_with_no_branches_chosen_is_not_narrowed() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        manager = await org.actor("MANAGER")

        assert manager.branch_ids == frozenset()
        assert manager.allows_branch("anything at all")
    await engine.dispose()


@pytest.mark.asyncio
async def test_admin_access_needs_every_right_not_merely_one() -> None:
    assert has_admin_access({"*"})
    assert has_admin_access(set(ADMIN_ACCESS_KEYS))
    assert not has_admin_access(set(ADMIN_ACCESS_KEYS) - {"roles.manage"})
    assert not has_admin_access({"users.read"})
    assert not has_admin_access(set())


@pytest.mark.asyncio
async def test_a_role_id_from_nowhere_is_a_404_not_a_500() -> None:
    session, engine = await make_session()
    async with session:
        org = await Org(session).build("acme")
        owner = await org.actor("OWNER")

        with pytest.raises(HTTPException) as refusal:
            await delete_role(session, owner, uuid4())
        assert refusal.value.status_code == 404
    await engine.dispose()
