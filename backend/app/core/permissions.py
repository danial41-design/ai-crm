from app.core.context import RecordScope

WILDCARD_PERMISSION = "*"

PERMISSION_KEYS = frozenset(
    {
        "organization.read",
        "organization.update",
        "organization.billing",
        "organization.delete",
        "users.read",
        "users.invite",
        "users.update",
        "users.remove",
        "roles.read",
        "roles.manage",
        "contacts.read",
        "contacts.create",
        "contacts.update",
        "contacts.delete",
        "companies.read",
        "companies.create",
        "companies.update",
        "companies.delete",
        "leads.read",
        "leads.create",
        "leads.update",
        "leads.move",
        "leads.delete",
        "leads.bulk_move",
        "leads.bulk_update",
        "deals.read",
        "deals.create",
        "deals.update",
        "deals.move",
        "deals.delete",
        "pipelines.read",
        "pipelines.create",
        "pipelines.update",
        "pipelines.delete",
        "pipelines.delete_stage",
        "products.read",
        "products.create",
        "products.update",
        "products.delete",
        "services.read",
        "services.create",
        "services.update",
        "services.delete",
        "tasks.read",
        "tasks.create",
        "tasks.update",
        "tasks.delete",
        "calendar.read",
        "calendar.create",
        "calendar.update",
        "calendar.delete",
        "teachers.read",
        "teachers.create",
        "teachers.update",
        "teachers.delete",
        "finance.read",
        "finance.create",
        "finance.update",
        "finance.delete",
        "passes.read",
        "passes.create",
        "passes.update",
        "passes.delete",
        "messages.read",
        "messages.send",
        "messages.bulk_send",
        "templates.create",
        "templates.update",
        "templates.delete",
        "automations.read",
        "automations.create",
        "automations.update",
        "automations.delete",
        "custom_fields.read",
        "custom_fields.create",
        "custom_fields.update",
        "custom_fields.delete",
        "analytics.read",
        "audit.read",
        "audit.export",
        "integrations.read",
        "integrations.create",
        "integrations.update",
        "integrations.delete",
        "knowledge.read",
        "knowledge.create",
        "knowledge.update",
        "knowledge.delete",
        "ai.use",
        "ai.autonomy.manage",
        "ai_activity.read",
    }
)

ADMIN_PERMISSIONS = PERMISSION_KEYS - {
    "organization.billing",
    "organization.delete",
}

MANAGER_PERMISSIONS = frozenset(
    {
        "organization.read",
        "users.read",
        "roles.read",
        "contacts.read",
        "contacts.create",
        "contacts.update",
        "contacts.delete",
        "companies.read",
        "companies.create",
        "companies.update",
        "companies.delete",
        "leads.read",
        "leads.create",
        "leads.update",
        "leads.move",
        "leads.delete",
        "leads.bulk_move",
        "leads.bulk_update",
        "deals.read",
        "deals.create",
        "deals.update",
        "deals.move",
        "deals.delete",
        "pipelines.read",
        "pipelines.create",
        "pipelines.update",
        "products.read",
        "products.create",
        "products.update",
        "products.delete",
        "services.read",
        "services.create",
        "services.update",
        "services.delete",
        "tasks.read",
        "tasks.create",
        "tasks.update",
        "tasks.delete",
        "calendar.read",
        "calendar.create",
        "calendar.update",
        "calendar.delete",
        "teachers.read",
        "teachers.create",
        "teachers.update",
        "teachers.delete",
        "finance.read",
        "finance.create",
        "finance.update",
        "finance.delete",
        "passes.read",
        "passes.create",
        "passes.update",
        "passes.delete",
        "messages.read",
        "messages.send",
        "messages.bulk_send",
        "templates.create",
        "templates.update",
        "templates.delete",
        "automations.read",
        "automations.create",
        "automations.update",
        "custom_fields.read",
        "custom_fields.create",
        "custom_fields.update",
        "analytics.read",
        "audit.read",
        "audit.export",
        "knowledge.read",
        "knowledge.create",
        "knowledge.update",
        "knowledge.delete",
        "ai.use",
        "ai_activity.read",
    }
)

EMPLOYEE_PERMISSIONS = frozenset(
    {
        "organization.read",
        "users.read",
        "contacts.read",
        "contacts.create",
        "contacts.update",
        "companies.read",
        "companies.create",
        "companies.update",
        "leads.read",
        "leads.create",
        "leads.update",
        "leads.move",
        "deals.read",
        "deals.create",
        "deals.update",
        "deals.move",
        "pipelines.read",
        "products.read",
        "services.read",
        "tasks.read",
        "tasks.create",
        "tasks.update",
        "tasks.delete",
        "calendar.read",
        "calendar.create",
        "calendar.update",
        "calendar.delete",
        "teachers.read",
        "finance.read",
        "passes.read",
        "messages.read",
        "messages.send",
        "templates.create",
        "templates.update",
        "templates.delete",
        "automations.read",
        "custom_fields.read",
        "analytics.read",
        "knowledge.read",
        "ai.use",
        "ai_activity.read",
    }
)

DEFAULT_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "OWNER": frozenset({WILDCARD_PERMISSION}),
    "ADMIN": ADMIN_PERMISSIONS,
    "MANAGER": MANAGER_PERMISSIONS,
    "EMPLOYEE": EMPLOYEE_PERMISSIONS,
}

#: Seniority of the bootstrapped roles. Only the ordering carries meaning: a
#: role may not create or edit one at or above its own rank, which is what stops
#: a manager writing themselves an owner-equivalent role.
SYSTEM_ROLE_RANKS = {"OWNER": 1000, "ADMIN": 800, "MANAGER": 500, "EMPLOYEE": 100}

ROLE_NAMES = {
    "OWNER": "Owner",
    "ADMIN": "Admin",
    "MANAGER": "Manager",
    "EMPLOYEE": "Employee",
}


#: At or above this level a member sees the organization's records rather than
#: only the ones assigned to them. It is MANAGER's level, which is where the line
#: has always been -- but expressed as a number, because the roles it used to be
#: read off can now be renamed, replaced or deleted, and a rule that only matched
#: their keys would quietly stop matching the day somebody built their own.
SUPERVISOR_RANK = 500

#: The keys the rule was originally written against. Kept as an additional way to
#: qualify, never as a requirement: a role row created before ``rank`` existed
#: carries the column default of 100, and dropping these would silently narrow
#: what its holders can see the moment this ships.
LEGACY_SUPERVISOR_KEYS = frozenset({"OWNER", "ADMIN", "MANAGER"})


def resolve_record_scope(
    permissions: frozenset[str],
    max_rank: int,
    role_keys: frozenset[str] = frozenset(),
) -> RecordScope:
    if WILDCARD_PERMISSION in permissions:
        return RecordScope.ALL
    if max_rank >= SUPERVISOR_RANK or role_keys & LEGACY_SUPERVISOR_KEYS:
        return RecordScope.ALL
    return RecordScope.ASSIGNED


assert set().union(*DEFAULT_ROLE_PERMISSIONS.values()) <= PERMISSION_KEYS | {WILDCARD_PERMISSION}
