"""The access catalogue: what a role can be granted, in words a person reads.

Nothing here invents authority. Every key is one the application already
enforces through ``actor.require(...)`` — the catalogue only gives those keys a
Russian label and an order, so an administrator picks "Удаление клиента" rather
than ``leads.delete``. A permission that appears here but is checked nowhere
would be a promise the product does not keep, so the module asserts on import
that its keys are a subset of :data:`PERMISSION_KEYS`.

The AlfaCRM reference lists rights for modules this product does not have
(складской учёт, SMS, VK, Podpislon, «Подписка»). Those are deliberately absent:
a switch for a feature that does not exist cannot be honoured.
"""

from __future__ import annotations

from typing import Any

from app.core.permissions import PERMISSION_KEYS

#: `(key, label)` in the order they should be shown inside a group.
Entry = tuple[str, str]


class Group:
    """One collapsible section of the permission tree."""

    __slots__ = ("key", "label", "entries")

    def __init__(self, key: str, label: str, entries: list[Entry]) -> None:
        self.key = key
        self.label = label
        self.entries = entries

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "permissions": [{"key": key, "label": label} for key, label in self.entries],
        }


#: Grouped the way the work is organised rather than the way the tables are:
#: "Клиенты" holds both the lead record and the contact behind it, because to an
#: operator those are one card.
GROUPS: list[Group] = [
    Group("ai", "ИИ", [
        ("ai.use", "Доступ к ассистенту"),
        ("ai_activity.read", "История действий ИИ"),
        ("ai.autonomy.manage", "Настройка автономности ИИ"),
    ]),
    Group("analytics", "Аналитика", [
        ("analytics.read", "Просмотр аналитики"),
        ("audit.read", "Журнал изменений"),
        ("audit.export", "Экспорт журнала"),
    ]),
    Group("clients", "Клиенты и воронка", [
        ("leads.read", "Просмотр клиентов"),
        ("leads.create", "Создание клиента"),
        ("leads.update", "Изменение клиента"),
        ("leads.move", "Перемещение по этапам"),
        ("leads.bulk_move", "Массовое перемещение"),
        ("leads.bulk_update", "Массовое изменение"),
        ("leads.delete", "Удаление клиента"),
        ("contacts.read", "Просмотр контактов"),
        ("contacts.create", "Создание контакта"),
        ("contacts.update", "Изменение контакта"),
        ("contacts.delete", "Удаление контакта"),
    ]),
    Group("deals", "Сделки", [
        ("deals.read", "Просмотр сделок"),
        ("deals.create", "Создание сделки"),
        ("deals.update", "Изменение сделки"),
        ("deals.move", "Перемещение по этапам"),
        ("deals.delete", "Удаление сделки"),
    ]),
    Group("messages", "Сообщения", [
        ("messages.read", "Просмотр переписки"),
        ("messages.send", "Отправка сообщений"),
        ("messages.bulk_send", "Массовая рассылка"),
        ("templates.create", "Создание шаблонов"),
        ("templates.update", "Изменение шаблонов"),
        ("templates.delete", "Удаление шаблонов"),
    ]),
    Group("lessons", "Уроки и расписание", [
        ("calendar.read", "Просмотр расписания"),
        ("calendar.create", "Создание урока"),
        ("calendar.update", "Изменение урока"),
        ("calendar.delete", "Удаление урока"),
    ]),
    Group("teachers", "Педагоги", [
        ("teachers.read", "Просмотр педагогов"),
        ("teachers.create", "Создание педагога"),
        ("teachers.update", "Изменение педагога"),
        ("teachers.delete", "Удаление педагога"),
    ]),
    Group("tasks", "Задачи", [
        ("tasks.read", "Просмотр задач"),
        ("tasks.create", "Создание задачи"),
        ("tasks.update", "Изменение задачи"),
        ("tasks.delete", "Удаление задачи"),
    ]),
    Group("finance", "Финансы", [
        ("finance.read", "Просмотр финансов"),
        ("finance.create", "Создание платежа"),
        ("finance.update", "Изменение платежа"),
        ("finance.delete", "Удаление платежа"),
    ]),
    Group("companies", "Юр. лица", [
        ("companies.read", "Просмотр организаций"),
        ("companies.create", "Создание организации"),
        ("companies.update", "Изменение организации"),
        ("companies.delete", "Удаление организации"),
    ]),
    Group("catalog", "Услуги и товары", [
        ("services.read", "Просмотр услуг"),
        ("services.create", "Создание услуги"),
        ("services.update", "Изменение услуги"),
        ("services.delete", "Удаление услуги"),
        ("products.read", "Просмотр товаров"),
        ("products.create", "Создание товара"),
        ("products.update", "Изменение товара"),
        ("products.delete", "Удаление товара"),
    ]),
    Group("knowledge", "База знаний", [
        ("knowledge.read", "Просмотр материалов"),
        ("knowledge.create", "Загрузка материалов"),
        ("knowledge.update", "Изменение материалов"),
        ("knowledge.delete", "Удаление материалов"),
    ]),
    Group("settings", "Настройки", [
        ("organization.read", "Просмотр настроек"),
        ("organization.update", "Изменение настроек"),
        ("organization.billing", "Тариф и оплата"),
        ("organization.delete", "Удаление организации"),
        ("pipelines.read", "Просмотр воронок"),
        ("pipelines.create", "Создание воронки"),
        ("pipelines.update", "Изменение воронки"),
        ("pipelines.delete_stage", "Удаление этапа"),
        ("pipelines.delete", "Удаление воронки"),
        ("custom_fields.read", "Просмотр доп. полей"),
        ("custom_fields.create", "Создание доп. поля"),
        ("custom_fields.update", "Изменение доп. поля"),
        ("custom_fields.delete", "Удаление доп. поля"),
        ("automations.read", "Просмотр автоматизаций"),
        ("automations.create", "Создание автоматизации"),
        ("automations.update", "Изменение автоматизации"),
        ("automations.delete", "Удаление автоматизации"),
        ("integrations.read", "Просмотр интеграций"),
        ("integrations.create", "Подключение интеграции"),
        ("integrations.update", "Изменение интеграции"),
        ("integrations.delete", "Отключение интеграции"),
    ]),
    Group("access", "Доступ в CRM", [
        ("users.read", "Просмотр сотрудников"),
        ("users.invite", "Добавление сотрудника"),
        ("users.update", "Изменение сотрудника"),
        ("users.remove", "Удаление сотрудника"),
        ("roles.read", "Просмотр ролей"),
        ("roles.manage", "Создание и изменение ролей"),
    ]),
]

#: Granting an action without the sight to use it produces a role that can
#: delete a client it cannot open. Saving a role adds the implied read.
IMPLIES: dict[str, str] = {}
for _group in GROUPS:
    _reads = [key for key, _ in _group.entries if key.endswith(".read")]
    for _key, _ in _group.entries:
        _module = _key.split(".", 1)[0]
        _read = f"{_module}.read"
        if _key != _read and _read in {key for key, _ in _group.entries}:
            IMPLIES[_key] = _read
# `roles.manage` implies seeing the roles it manages.
IMPLIES["roles.manage"] = "roles.read"
IMPLIES["audit.export"] = "audit.read"


def expand(keys: set[str]) -> set[str]:
    """Add every permission the chosen ones cannot work without."""
    resolved = set(keys)
    # A fixed point rather than one pass: an implication may itself imply.
    changed = True
    while changed:
        changed = False
        for key in list(resolved):
            implied = IMPLIES.get(key)
            if implied and implied not in resolved:
                resolved.add(implied)
                changed = True
    return resolved


#: Every section of the workspace, with the permission that makes it reachable.
#: The frontend rail is built from this, and so is the route guard, so a section
#: cannot be visible in one and closed in the other.
MENU: list[dict[str, str]] = [
    {"key": "ai", "label": "ИИ", "permission": "ai.use"},
    {"key": "analytics", "label": "Аналитика", "permission": "analytics.read"},
    {"key": "lessons", "label": "Уроки", "permission": "calendar.read"},
    {"key": "tasks", "label": "Задачи", "permission": "tasks.read"},
    {"key": "clients", "label": "Клиенты", "permission": "leads.read"},
    {"key": "messages", "label": "Сообщения", "permission": "messages.read"},
    {"key": "calls", "label": "Звонки", "permission": "leads.read"},
    {"key": "groups", "label": "Группы", "permission": "integrations.read"},
    {"key": "teachers", "label": "Педагоги", "permission": "teachers.read"},
    {"key": "finance", "label": "Финансы", "permission": "finance.read"},
    {"key": "passes", "label": "Абонементы", "permission": "integrations.read"},
    {"key": "leads", "label": "Лиды", "permission": "leads.read"},
    {"key": "companies", "label": "Юр. лица", "permission": "companies.read"},
    {"key": "informer", "label": "Информер", "permission": "integrations.read"},
    {"key": "directories", "label": "Справочники", "permission": "integrations.read"},
    {"key": "settings", "label": "Настройки", "permission": "organization.read"},
    {"key": "access", "label": "Доступ в CRM", "permission": "users.read"},
]

MENU_KEYS = frozenset(item["key"] for item in MENU)

CATALOG_KEYS = frozenset(key for group in GROUPS for key, _ in group.entries)

#: What "administrative access" means, as rights rather than as a role name.
#:
#: An organization that keeps nobody holding all of these can no longer add a
#: person, change anyone's role, or repair its own permissions — it is locked
#: out. Every guard against that state is written against this set, which is why
#: the role called «Владелец» carries no special protection: it is protected
#: exactly as much as it is the last thing holding these rights.
ADMIN_ACCESS_KEYS = frozenset(
    {"users.read", "users.invite", "users.update", "users.remove", "roles.read", "roles.manage"}
)


def has_admin_access(permissions: frozenset[str] | set[str]) -> bool:
    return "*" in permissions or ADMIN_ACCESS_KEYS <= set(permissions)


#: Sections a router serves, by its own prefix. A member whose administrator
#: narrowed them out of a section is refused by the API as well as by the rail —
#: hiding an entry a direct URL still reaches is not a control.
#:
#: Several sections read one router (``/leads`` backs both «Клиенты» and «Лиды»),
#: so a prefix maps to every section it serves and any one of them opens it.
#: Routers shared by sections that cannot be told apart from the request — the
#: generic entity routes, the education snapshot store — are deliberately absent
#: rather than guarded by a guess.
SECTION_ROUTERS: dict[str, tuple[str, ...]] = {
    "/access": ("access",),
    "/analytics": ("analytics",),
    "/calls": ("calls",),
    "/finance": ("finance",),
    "/leads": ("clients", "leads"),
    "/lessons": ("lessons",),
    "/messages": ("messages",),
    "/teachers": ("teachers",),
}


# --- role templates ----------------------------------------------------------

#: A preset, not a second security system. Picking one fills the form in; every
#: value it wrote is then editable, and what the role finally holds is whatever
#: was saved. Nothing reads ``template`` when deciding what a member may do.
#:
#: `icon` is a slug the frontend maps to its own icon set — sending a component
#: name would tie the API to one UI library.
class Template:
    __slots__ = ("key", "label", "description", "icon", "rank", "menu_items", "permissions")

    def __init__(
        self,
        key: str,
        label: str,
        description: str,
        icon: str,
        rank: int,
        menu_items: list[str],
        permissions: set[str],
    ) -> None:
        self.key = key
        self.label = label
        self.description = description
        self.icon = icon
        self.rank = rank
        self.menu_items = menu_items
        self.permissions = permissions

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "icon": self.icon,
            "rank": self.rank,
            "menu_items": list(self.menu_items),
            "permissions": sorted(self.permissions),
        }


_READ_ONLY = {key for key in CATALOG_KEYS if key.endswith(".read")}

#: Everything an administrator may hold. Billing and deleting the organization
#: stay with the owner: they end the account rather than operate it.
_ADMIN = CATALOG_KEYS - {"organization.billing", "organization.delete"}

_MANAGER = {
    "ai.use", "ai_activity.read",
    "analytics.read",
    "leads.read", "leads.create", "leads.update", "leads.move",
    "leads.bulk_move", "leads.bulk_update",
    "contacts.read", "contacts.create", "contacts.update",
    "deals.read", "deals.create", "deals.update", "deals.move",
    "messages.read", "messages.send", "messages.bulk_send",
    "templates.create", "templates.update",
    "tasks.read", "tasks.create", "tasks.update", "tasks.delete",
    "companies.read", "companies.create", "companies.update",
    "pipelines.read", "custom_fields.read", "services.read", "products.read",
    "knowledge.read",
}

_TEACHER = {
    "calendar.read", "calendar.create", "calendar.update",
    "teachers.read",
    "leads.read", "contacts.read",
    "tasks.read", "tasks.create", "tasks.update",
    "messages.read", "messages.send",
    "knowledge.read",
}

_EMPLOYEE = {
    "ai.use",
    "analytics.read",
    "leads.read", "leads.create", "leads.update", "leads.move",
    "contacts.read", "contacts.create", "contacts.update",
    "tasks.read", "tasks.create", "tasks.update",
    "messages.read", "messages.send",
    "knowledge.read",
}

TEMPLATES: list[Template] = [
    Template(
        "admin", "Администратор", "Полное управление CRM", "shield", 800,
        [item["key"] for item in MENU],
        _ADMIN,
    ),
    Template(
        "manager", "Менеджер", "Клиенты, продажи, сообщения и AI", "briefcase", 500,
        ["ai", "analytics", "clients", "messages", "calls", "tasks", "leads"],
        _MANAGER,
    ),
    Template(
        "teacher", "Педагог", "Уроки, группы, клиенты и расписание", "graduation", 200,
        ["lessons", "tasks", "clients", "groups", "teachers", "messages"],
        _TEACHER,
    ),
    Template(
        "employee", "Сотрудник", "Основные рабочие функции", "user", 100,
        ["clients", "tasks", "messages", "analytics"],
        _EMPLOYEE,
    ),
    Template(
        "viewer", "Только просмотр", "Просмотр без изменения данных", "eye", 50,
        ["analytics", "clients", "messages", "lessons", "tasks", "teachers", "finance"],
        _READ_ONLY,
    ),
    # Deliberately empty: «Настроить вручную» is the absence of a preset, and an
    # empty `menu_items` here reads as "not narrowed" only because a role with no
    # permissions opens nothing anyway.
    Template(
        "custom",
        "Настроить вручную",
        "Создать собственную конфигурацию",
        "sliders",
        100,
        [],
        set(),
    ),
]

TEMPLATE_KEYS = frozenset(template.key for template in TEMPLATES)

# A preset that grants a right the product does not enforce would silently do
# nothing; a section key that is not in the rail would never appear.
for _template in TEMPLATES:
    assert _template.permissions <= CATALOG_KEYS, sorted(_template.permissions - CATALOG_KEYS)
    assert set(_template.menu_items) <= MENU_KEYS, sorted(set(_template.menu_items) - MENU_KEYS)

# A label for a key nothing enforces is a switch that does nothing. Caught here,
# at import, rather than by an administrator wondering why it had no effect.
assert CATALOG_KEYS <= PERMISSION_KEYS, sorted(CATALOG_KEYS - PERMISSION_KEYS)


def catalog() -> dict[str, Any]:
    """What `GET /access/permissions` returns."""
    return {
        "groups": [group.as_dict() for group in GROUPS],
        "menu": MENU,
        "implies": IMPLIES,
        "templates": [template.as_dict() for template in TEMPLATES],
        # So the role editor can warn before a change strands the organization,
        # in the same terms the server refuses it.
        "admin_access": sorted(ADMIN_ACCESS_KEYS),
    }


def allowed_menu(permissions: frozenset[str], menu_items: list[str] | None) -> list[str]:
    """The sections a member may actually open.

    Two gates, both of which must pass. The permission decides whether the data
    behind a section is readable at all; ``menu_items`` is the administrator's
    narrower choice on top of that. An empty ``menu_items`` means "not narrowed"
    — which is what every role created before the column existed holds, so an
    upgrade never silently removes somebody's sections.
    """
    wildcard = "*" in permissions
    chosen = set(menu_items or [])
    return [
        item["key"]
        for item in MENU
        if (wildcard or item["permission"] in permissions)
        and (not chosen or item["key"] in chosen)
    ]
