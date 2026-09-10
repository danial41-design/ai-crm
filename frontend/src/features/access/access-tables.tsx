"use client";

import {
  Archive,
  ArchiveRestore,
  Copy,
  KeyRound,
  MoreHorizontal,
  Pencil,
  Trash2,
  UserRound,
} from "lucide-react";
import { Avatar, Checkbox, Pill, Skeleton } from "@/components/ui/controls";
import { Menu, type MenuItem } from "@/components/ui/overlay";
import { formatPhone } from "@/lib/phone";
import type { AccessRole, AccessUser, PermissionCatalog } from "@/lib/contracts";

/* ==========================================================================
   The two lists of «Доступ в CRM».

   Both are tables on desktop and cards on phones, matching every other section.
   Row actions are filtered by what the viewer may actually do — a menu whose
   every entry is refused is worse than a shorter menu.
   ========================================================================== */

const STATUS: Record<AccessUser["status"], { label: string; tone: "success" | "warn" | "quiet" }> = {
  ACTIVE: { label: "Активен", tone: "success" },
  INVITED: { label: "Приглашён", tone: "warn" },
  DISABLED: { label: "Отключён", tone: "quiet" },
};

/**
 * "Сегодня, 15:32" / "Вчера, 20:14" / "07.08.2026, 15:32" / "Никогда".
 *
 * A raw timestamp answers "when" only after the reader does the arithmetic;
 * the useful question here is "recently, or not at all".
 */
export function formatLastLogin(iso: string | null): string {
  if (!iso) return "Никогда";
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "Никогда";
  const time = at.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  const sameDay = (a: Date, b: Date) =>
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  if (sameDay(at, today)) return `Сегодня, ${time}`;
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (sameDay(at, yesterday)) return `Вчера, ${time}`;
  return `${at.toLocaleDateString("ru-RU")}, ${time}`;
}

export type UserActions = {
  onOpen: (user: AccessUser) => void;
  onEdit: (user: AccessUser) => void;
  onResetPassword: (user: AccessUser) => void;
  onSetStatus: (user: AccessUser, status: AccessUser["status"]) => void;
  onDelete: (user: AccessUser) => void;
};

export type UserAbilities = { update: boolean; remove: boolean; self: string | null };

function userMenu(user: AccessUser, actions: UserActions, can: UserAbilities): Array<MenuItem | "separator"> {
  const isSelf = user.membership_id === can.self;
  const items: Array<MenuItem | "separator"> = [
    { label: "Открыть", icon: <UserRound size={15} strokeWidth={1.8} />, onSelect: () => actions.onOpen(user) },
  ];
  if (can.update) {
    items.push(
      { label: "Редактировать", icon: <Pencil size={15} strokeWidth={1.8} />, onSelect: () => actions.onEdit(user) },
      { label: "Сбросить пароль", icon: <KeyRound size={15} strokeWidth={1.8} />, onSelect: () => actions.onResetPassword(user) },
      "separator",
      user.status === "DISABLED"
        ? {
            label: "Восстановить",
            icon: <ArchiveRestore size={15} strokeWidth={1.8} />,
            onSelect: () => actions.onSetStatus(user, "ACTIVE"),
          }
        : {
            label: "Деактивировать",
            icon: <Archive size={15} strokeWidth={1.8} />,
            // Disabling yourself locks you out of the very screen that could
            // undo it, so the option is not offered.
            disabled: isSelf,
            hint: isSelf ? "это вы" : undefined,
            onSelect: () => actions.onSetStatus(user, "DISABLED"),
          },
    );
  }
  if (can.remove) {
    items.push({
      label: "Удалить",
      icon: <Trash2 size={15} strokeWidth={1.8} />,
      danger: true,
      disabled: isSelf,
      hint: isSelf ? "это вы" : undefined,
      onSelect: () => actions.onDelete(user),
    });
  }
  return items;
}

function RowMenu({ label, items }: { label: string; items: Array<MenuItem | "separator"> }) {
  return (
    <Menu
      align="end"
      label={label}
      items={items}
      trigger={({ open, onClick, ref }) => (
        <button
          ref={ref}
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            onClick();
          }}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label={label}
          className={`grid h-8 w-8 place-items-center rounded-[8px] text-muted transition-colors hover:bg-panel-hover hover:text-fg ${open ? "bg-panel-hover text-fg" : ""}`}
        >
          <MoreHorizontal size={17} strokeWidth={1.9} />
        </button>
      )}
    />
  );
}

const HEAD = "whitespace-nowrap px-3 py-2 text-left text-[12px] font-medium text-faint";

export function UsersTable({
  users,
  branchNames,
  selected,
  onSelect,
  onSelectAll,
  actions,
  can,
}: {
  users: readonly AccessUser[];
  branchNames: Map<string, string>;
  selected: ReadonlySet<string>;
  onSelect: (id: string, next: boolean) => void;
  onSelectAll: (next: boolean) => void;
  actions: UserActions;
  can: UserAbilities;
}) {
  const allSelected = users.length > 0 && users.every((item) => selected.has(item.membership_id));
  const someSelected = !allSelected && users.some((item) => selected.has(item.membership_id));

  return (
    <div className="hidden overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel [contain:paint] md:block">
      <div className="overflow-x-auto overscroll-x-contain">
        <table className="w-full table-fixed border-collapse" style={{ minWidth: 1000 }}>
          <caption className="sr-only">Сотрудники</caption>
          <thead>
            <tr className="border-b border-line bg-panel-subtle">
              <th scope="col" className="w-[46px] px-3 py-2">
                <Checkbox
                  checked={allSelected}
                  indeterminate={someSelected}
                  onChange={onSelectAll}
                  label="Выбрать всех на странице"
                />
              </th>
              <th scope="col" className={HEAD}>Пользователь</th>
              <th scope="col" className={`${HEAD} w-[190px]`}>Роль</th>
              <th scope="col" className={`${HEAD} hidden w-[150px] xl:table-cell`}>Филиалы</th>
              <th scope="col" className={`${HEAD} w-[150px]`}>Телефон</th>
              <th scope="col" className={`${HEAD} w-[160px]`}>Последний вход</th>
              <th scope="col" className={`${HEAD} w-[118px]`}>Статус</th>
              <th scope="col" className="w-[52px] px-2 py-2"><span className="sr-only">Действия</span></th>
            </tr>
          </thead>
          <tbody>
            {users.map((user) => {
              const picked = selected.has(user.membership_id);
              const status = STATUS[user.status];
              return (
                <tr
                  key={user.membership_id}
                  onClick={() => actions.onOpen(user)}
                  className={`h-[68px] cursor-pointer border-b border-line transition-colors last:border-b-0
                              ${picked ? "bg-info-soft" : "hover:bg-panel-subtle"}`}
                >
                  <td className="px-3" onClick={(event) => event.stopPropagation()}>
                    <Checkbox
                      checked={picked}
                      onChange={(next) => onSelect(user.membership_id, next)}
                      label={`Выбрать ${user.full_name}`}
                    />
                  </td>
                  <td className="px-3">
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Avatar name={user.full_name} size={34} />
                      <span className="flex min-w-0 flex-col leading-tight">
                        <span className="truncate text-[13.5px] font-medium tracking-[-.01em] text-heading">
                          {user.full_name}
                        </span>
                        <span className="truncate text-[12px] text-muted">{user.email}</span>
                      </span>
                    </span>
                  </td>
                  <td className="px-3">
                    <span className="truncate text-[13px] text-fg">
                      {user.roles.map((role) => role.name).join(", ") || (
                        <span className="text-faint">Без роли</span>
                      )}
                    </span>
                  </td>
                  <td className="hidden px-3 xl:table-cell">
                    <span className="truncate text-[13px] text-fg">
                      {user.branch_ids.length === 0 ? (
                        <span className="text-faint">—</span>
                      ) : (
                        user.branch_ids.map((id) => branchNames.get(id) ?? `#${id}`).join(", ")
                      )}
                    </span>
                  </td>
                  <td className="px-3">
                    <span className="truncate text-[13px] text-fg">
                      {user.phone ? formatPhone(user.phone) : <span className="text-faint">—</span>}
                    </span>
                  </td>
                  <td className="px-3">
                    <span className="text-[13px] text-muted" title={user.last_login_at ?? undefined}>
                      {formatLastLogin(user.last_login_at)}
                    </span>
                  </td>
                  <td className="px-3"><Pill tone={status.tone}>{status.label}</Pill></td>
                  <td className="px-2" onClick={(event) => event.stopPropagation()}>
                    <RowMenu label={`Действия: ${user.full_name}`} items={userMenu(user, actions, can)} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function UserCards({
  users,
  actions,
  can,
}: {
  users: readonly AccessUser[];
  actions: UserActions;
  can: UserAbilities;
}) {
  return (
    <ul className="flex flex-col gap-2 md:hidden">
      {users.map((user) => {
        const status = STATUS[user.status];
        return (
          <li key={user.membership_id}>
            <div className="flex items-center gap-3 rounded-[14px] border border-line bg-panel p-3 shadow-panel">
              <Avatar name={user.full_name} size={38} />
              <button
                type="button"
                onClick={() => actions.onOpen(user)}
                className="flex min-h-[44px] min-w-0 flex-1 flex-col items-start justify-center gap-1 text-left"
              >
                <span className="w-full truncate text-[14.5px] font-medium tracking-[-.01em] text-heading">
                  {user.full_name}
                </span>
                <span className="w-full truncate text-[12px] text-muted">{user.email}</span>
                <span className="flex flex-wrap items-center gap-1.5">
                  <Pill tone={status.tone}>{status.label}</Pill>
                  <span className="text-[12px] text-muted">
                    {user.roles.map((role) => role.name).join(", ")}
                  </span>
                </span>
              </button>
              <RowMenu label={`Действия: ${user.full_name}`} items={userMenu(user, actions, can)} />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export type RoleActions = {
  onEdit: (role: AccessRole) => void;
  onCopy: (role: AccessRole) => void;
  onDelete: (role: AccessRole) => void;
};

export function RolesTable({
  roles,
  catalog,
  actions,
  canManage,
}: {
  roles: readonly AccessRole[];
  catalog: PermissionCatalog | null;
  actions: RoleActions;
  canManage: boolean;
}) {
  const sections = catalog?.menu.length ?? 0;
  return (
    <div className="overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel [contain:paint]">
      <div className="overflow-x-auto overscroll-x-contain">
        <table className="w-full table-fixed border-collapse" style={{ minWidth: 880 }}>
          <caption className="sr-only">Роли</caption>
          <thead>
            <tr className="border-b border-line bg-panel-subtle">
              <th scope="col" className={HEAD}>Название</th>
              <th scope="col" className={`${HEAD} w-[130px]`}>Уровень</th>
              <th scope="col" className={`${HEAD} w-[130px]`}>Пользователей</th>
              <th scope="col" className={`${HEAD} w-[150px]`}>Разделов</th>
              <th scope="col" className={`${HEAD} w-[130px]`}>Прав</th>
              <th scope="col" className={`${HEAD} w-[130px]`}>Статус</th>
              <th scope="col" className="w-[52px] px-2 py-2"><span className="sr-only">Действия</span></th>
            </tr>
          </thead>
          <tbody>
            {roles.map((role) => {
              // Two gates, and the count has to reflect both: the permissions
              // decide which sections are reachable at all, and `menu_items` is
              // the administrator's narrowing on top. Empty means "not narrowed",
              // so the answer there is everything the permissions already allow —
              // reporting 16 of 16 for a role that can open four would be a
              // number nobody could reconcile with the sidebar.
              const reachable = role.is_full_access
                ? (catalog?.menu ?? [])
                : (catalog?.menu ?? []).filter((item) => role.permissions.includes(item.permission));
              const chosen = new Set(role.menu_items);
              const opened =
                role.menu_items.length === 0
                  ? reachable.length
                  : reachable.filter((item) => chosen.has(item.key)).length;
              const items: Array<MenuItem | "separator"> = [
                {
                  label: canManage ? "Редактировать" : "Посмотреть",
                  icon: <Pencil size={15} strokeWidth={1.8} />,
                  onSelect: () => actions.onEdit(role),
                },
              ];
              if (canManage) {
                items.push({
                  label: "Копировать",
                  icon: <Copy size={15} strokeWidth={1.8} />,
                  onSelect: () => actions.onCopy(role),
                });
                items.push("separator");
                // Never disabled for being standard. A role in use is still
                // offered: the dialog behind it asks where its people go, which
                // is the only thing that was ever missing. The one genuinely
                // impossible case is the last way into the CRM, and the server
                // has already worked out which role that is.
                items.push({
                  label: "Удалить",
                  icon: <Trash2 size={15} strokeWidth={1.8} />,
                  danger: true,
                  disabled: !role.removable,
                  hint: !role.removable
                    ? "последний админ"
                    : role.users > 0
                      ? `${role.users}`
                      : undefined,
                  onSelect: () => actions.onDelete(role),
                });
              }
              return (
                <tr
                  key={role.id}
                  onClick={() => actions.onEdit(role)}
                  className="h-[64px] cursor-pointer border-b border-line transition-colors last:border-b-0 hover:bg-panel-subtle"
                >
                  <td className="px-3">
                    <span className="flex min-w-0 flex-col leading-tight">
                      <span className="truncate text-[13.5px] font-medium tracking-[-.01em] text-heading">
                        {role.name}
                      </span>
                      <span className="truncate font-mono text-[11.5px] text-faint">{role.key}</span>
                    </span>
                  </td>
                  <td className="px-3"><span className="text-[13px] tabular-nums text-fg">{role.rank}</span></td>
                  <td className="px-3"><span className="text-[13px] text-fg">{role.users}</span></td>
                  <td className="px-3">
                    <span className="text-[13px] text-fg">
                      {sections === 0 ? "—" : `${opened} из ${sections}`}
                    </span>
                  </td>
                  <td className="px-3">
                    <span className="text-[13px] text-fg">
                      {role.is_full_access ? "Все права" : role.permission_count}
                    </span>
                  </td>
                  {/* Where the role came from, not whether it can be touched:
                      «Стандартная» means "created with the organization" and
                      leaves every action available. A role that is switched off
                      is the one state worth flagging over its origin. */}
                  <td className="px-3">
                    {!role.is_active ? (
                      <Pill tone="neutral">Отключена</Pill>
                    ) : role.is_system ? (
                      <Pill tone="quiet">Стандартная</Pill>
                    ) : (
                      <Pill tone="info">Пользовательская</Pill>
                    )}
                  </td>
                  <td className="px-2" onClick={(event) => event.stopPropagation()}>
                    <RowMenu label={`Действия: ${role.name}`} items={items} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function AccessSkeleton() {
  return (
    <div className="overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel">
      {Array.from({ length: 6 }, (_, index) => (
        <div key={index} className="flex h-[68px] items-center gap-3 border-b border-line px-4 last:border-b-0">
          <Skeleton className="h-[18px] w-[18px] rounded-[6px]" />
          <Skeleton className="h-[34px] w-[34px] rounded-full" />
          <Skeleton className="h-3.5 w-[22%]" />
          <Skeleton className="ml-auto h-3.5 w-[140px]" />
          <Skeleton className="h-[18px] w-[86px] rounded-full" />
        </div>
      ))}
    </div>
  );
}
