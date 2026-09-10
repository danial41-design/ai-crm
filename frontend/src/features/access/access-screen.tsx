"use client";

import { KeyRound, Plus, RefreshCw, Search, ShieldOff, SlidersHorizontal, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSession } from "@/components/layout/session";
import { useConfirm } from "@/components/ui/confirm";
import { Button, FIELD, Field, Segmented } from "@/components/ui/controls";
import { Menu, Popover } from "@/components/ui/overlay";
import { Toast, useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { ClientsPagination, PAGE_SIZES } from "@/features/clients/clients-pagination";
import { useBranches } from "@/features/teachers/use-teachers";
import type { AccessRole, AccessUser } from "@/lib/contracts";
import {
  AccessSkeleton,
  RolesTable,
  UserCards,
  UsersTable,
  type RoleActions,
  type UserActions,
} from "./access-tables";
import { RoleDeleteModal } from "./role-delete-modal";
import { RoleFormModal } from "./role-form-modal";
import { UserFormModal } from "./user-form-modal";
import { useAccessUsers, useCatalog, useRoles } from "./use-access";

type Tab = "users" | "roles";
type UserForm = { mode: "create" } | { mode: "edit"; user: AccessUser };
type RoleForm = { mode: "create" } | { mode: "edit"; role: AccessRole };

const SEARCH_DEBOUNCE = 350;

const QUICK = [
  { value: "ACTIVE", label: "Активные" },
  { value: "DISABLED", label: "Архивные" },
  { value: "", label: "Все" },
];

/**
 * «Доступ в CRM».
 *
 * Two lists over the authorization the product already has: the people in the
 * organization and the roles that decide what each of them may do. Nothing here
 * is a second source of truth — every action is an endpoint that re-checks the
 * same permission, and the controls below only hide what the caller would be
 * refused anyway.
 *
 * Switching tabs is a URL replace and nothing else: both lists stay mounted with
 * their data, so coming back to a tab is instant rather than a second fetch.
 */
export function AccessScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const { can, me } = useSession();
  const { toast, show, dismiss } = useToast();
  const { ask, dialog } = useConfirm();
  const { branches } = useBranches();

  const canReadRoles = can("roles.read");
  const canManageRoles = can("roles.manage");
  const canCreateUsers = can("users.invite");
  const canUpdateUsers = can("users.update");
  const canRemoveUsers = can("users.remove");

  const requested = params.get("tab") === "roles" ? "roles" : "users";
  const tab: Tab = requested === "roles" && !canReadRoles ? "users" : requested;

  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("ACTIVE");
  const [roleKey, setRoleKey] = useState("");
  const [branchId, setBranchId] = useState("");
  const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [userForm, setUserForm] = useState<UserForm | null>(null);
  const [roleForm, setRoleForm] = useState<RoleForm | null>(null);
  const [roleToDelete, setRoleToDelete] = useState<AccessRole | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(typed), SEARCH_DEBOUNCE);
    return () => window.clearTimeout(timer);
  }, [typed]);

  const token = JSON.stringify([search, status, roleKey, branchId, pageSize]);
  const [paged, setPaged] = useState({ token, page: 1 });
  const page = paged.token === token ? paged.page : 1;

  const { users, total, loading, error, reload, patchLocally } = useAccessUsers({
    search,
    status,
    roleKey,
    branchId,
    page,
    pageSize,
  });
  const { roles, reload: reloadRoles } = useRoles(canReadRoles);
  const catalog = useCatalog(canReadRoles);

  const branchNames = useMemo(
    () => new Map(branches.map((branch) => [branch.id, branch.name])),
    [branches],
  );
  // The caller's own seniority: the ceiling on the roles they may write or hand out.
  // 1000 is the schema's ceiling, so an owner's "maximum" reads as a real level
  // rather than the sentinel the wildcard would otherwise show.
  const myRank = useMemo(() => {
    if (can("*")) return 1000;
    const mine = roles.filter((role) => me?.roles.includes(role.key));
    return Math.max(0, ...mine.map((role) => role.rank));
  }, [roles, me, can]);

  const picked = useMemo(
    () => users.filter((user) => selected.has(user.membership_id)),
    [users, selected],
  );

  const filtersOn = [roleKey, branchId].filter(Boolean).length;

  const setTab = (next: Tab) => router.replace(next === "users" ? "/access" : "/access?tab=roles");

  const refresh = useCallback(async () => {
    await reload();
    await reloadRoles();
  }, [reload, reloadRoles]);

  /**
   * A user change, shown before the server has agreed to it.
   *
   * Safe here because the change is one field on one row and the row is already
   * on screen: if the request fails the previous value is put back and the toast
   * says why, which is a smaller lie than a table that freezes for a round trip
   * on every status toggle.
   */
  const patchUser = async (user: AccessUser, body: Partial<AccessUser>, done: string) => {
    const previous = user;
    patchLocally(user.membership_id, body);
    setBusy(true);
    try {
      await api(`/access/users/${user.membership_id}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      show("success", done);
      await reload();
    } catch (reason) {
      patchLocally(previous.membership_id, previous);
      show("danger", reason instanceof Error ? reason.message : "Не удалось сохранить.");
    } finally {
      setBusy(false);
    }
  };

  const userActions: UserActions = {
    onOpen: (user) => canUpdateUsers && setUserForm({ mode: "edit", user }),
    onEdit: (user) => setUserForm({ mode: "edit", user }),
    onResetPassword: (user) =>
      ask({
        title: "Сбросить пароль?",
        body: (
          <>
            Текущий пароль «{user.full_name}» перестанет работать. Новый будет показан один раз —
            сохраните его сразу.
          </>
        ),
        confirmLabel: "Сбросить",
        onConfirm: async () => {
          const result = await api<{ password: string }>(
            `/access/users/${user.membership_id}/password`,
            { method: "POST", body: JSON.stringify({}) },
          );
          show("success", `Новый пароль: ${result.password}`);
        },
      }),
    onSetStatus: (user, next) =>
      void patchUser(
        user,
        { status: next },
        next === "ACTIVE" ? "Сотрудник восстановлен" : "Сотрудник деактивирован",
      ),
    onDelete: (user) =>
      ask({
        title: `Удалить «${user.full_name}»?`,
        body: "Сотрудник потеряет доступ к организации. Это действие необратимо.",
        confirmLabel: "Удалить",
        danger: true,
        onConfirm: async () => {
          await api(`/access/users/${user.membership_id}`, { method: "DELETE" });
          await refresh();
          show("success", "Сотрудник удалён");
        },
      }),
  };

  const roleActions: RoleActions = {
    onEdit: (role) => setRoleForm({ mode: "edit", role }),
    onCopy: (role) => {
      void (async () => {
        setBusy(true);
        try {
          const copy = await api<AccessRole>(`/access/roles/${role.id}/copy`, { method: "POST" });
          await reloadRoles();
          show("success", `Создана «${copy.name}»`);
          // Straight into the copy, which is the only reason to have made one.
          setRoleForm({ mode: "edit", role: copy });
        } catch (reason) {
          show("danger", reason instanceof Error ? reason.message : "Не удалось скопировать роль.");
        } finally {
          setBusy(false);
        }
      })();
    },
    onDelete: (role) => setRoleToDelete(role),
  };

  return (
    <div className="flex flex-col gap-4">
      {canReadRoles && (
        <Segmented
          label="Раздел"
          value={tab}
          onChange={setTab}
          className="w-[240px]"
          options={[
            { value: "users", label: "Пользователи" },
            { value: "roles", label: "Роли" },
          ]}
        />
      )}

      {tab === "users" ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {canCreateUsers && (
              <Button variant="primary" onClick={() => setUserForm({ mode: "create" })}>
                <Plus size={16} strokeWidth={2.2} />
                Добавить
              </Button>
            )}
            {canUpdateUsers && (
              <Button
                disabled={picked.length !== 1}
                onClick={() => picked[0] && setUserForm({ mode: "edit", user: picked[0] })}
                title={picked.length === 0 ? "Выберите одного сотрудника" : undefined}
              >
                Править
              </Button>
            )}
            <Menu
              label="Другое"
              items={[
                {
                  label: "Обновить список",
                  icon: <RefreshCw size={15} strokeWidth={1.8} />,
                  onSelect: () => void refresh(),
                },
                ...(canUpdateUsers
                  ? [
                      {
                        label: "Деактивировать выбранных",
                        disabled: picked.length === 0 || busy,
                        hint: picked.length === 0 ? "выберите" : String(picked.length),
                        onSelect: () => {
                          for (const user of picked) {
                            void patchUser(user, { status: "DISABLED" }, "Сотрудники деактивированы");
                          }
                        },
                      },
                    ]
                  : []),
              ]}
              trigger={({ open, onClick, ref }) => (
                <Button ref={ref} onClick={onClick} aria-haspopup="menu" aria-expanded={open}>
                  Другое
                </Button>
              )}
            />
            <label className="relative ml-auto flex min-w-0 items-center">
              <span className="sr-only">Поиск сотрудника</span>
              <Search size={15} strokeWidth={1.9} className="pointer-events-none absolute left-3 text-faint" />
              <input
                type="search"
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
                placeholder="Поиск: ФИО, e-mail или телефон…"
                className="h-[34px] w-full min-w-0 rounded-[10px] border border-line bg-panel pl-9 pr-3 text-[13px] text-fg outline-none transition-colors placeholder:text-faint focus:border-line-strong sm:w-[260px]"
              />
            </label>
            <UserFilter
              roles={roles}
              branches={branches}
              roleKey={roleKey}
              branchId={branchId}
              active={filtersOn}
              onRole={setRoleKey}
              onBranch={setBranchId}
              onReset={() => {
                setRoleKey("");
                setBranchId("");
              }}
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div role="tablist" aria-label="Быстрые фильтры" className="flex gap-1.5">
              {QUICK.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  role="tab"
                  aria-selected={status === chip.value}
                  onClick={() => setStatus(chip.value)}
                  className={`inline-flex h-[32px] shrink-0 items-center whitespace-nowrap rounded-full border px-3.5 text-[12.5px] font-medium transition-colors
                              ${status === chip.value
                                ? "border-transparent bg-fg text-panel"
                                : "border-line bg-panel text-muted hover:bg-panel-hover hover:text-fg"}`}
                >
                  {chip.label}
                </button>
              ))}
            </div>
            {filtersOn > 0 && (
              <button
                type="button"
                onClick={() => {
                  setRoleKey("");
                  setBranchId("");
                }}
                className="inline-flex h-[32px] items-center gap-1.5 rounded-full border border-line bg-panel px-3 text-[12.5px] text-muted transition-colors hover:bg-panel-hover hover:text-fg"
              >
                <X size={13} strokeWidth={2.2} />
                Сбросить фильтры
              </button>
            )}
          </div>

          {loading ? (
            <AccessSkeleton />
          ) : error ? (
            <Empty
              title="Не удалось загрузить сотрудников"
              hint={error}
              action={
                <Button variant="primary" onClick={() => void refresh()}>
                  <RefreshCw size={15} strokeWidth={1.9} />
                  Повторить
                </Button>
              }
            />
          ) : users.length === 0 ? (
            <Empty
              title="Пользователи не найдены"
              hint={
                filtersOn > 0 || search
                  ? "Ни один сотрудник не подходит под фильтры. Попробуйте сбросить их."
                  : "Добавьте сотрудника и настройте его доступ к CRM."
              }
              action={
                canCreateUsers ? (
                  <Button variant="primary" onClick={() => setUserForm({ mode: "create" })}>
                    <Plus size={15} strokeWidth={2.2} />
                    Добавить
                  </Button>
                ) : null
              }
            />
          ) : (
            <>
              <UsersTable
                users={users}
                branchNames={branchNames}
                selected={selected}
                onSelect={(id, next) =>
                  setSelected((current) => {
                    const draft = new Set(current);
                    if (next) draft.add(id);
                    else draft.delete(id);
                    return draft;
                  })
                }
                onSelectAll={(next) =>
                  setSelected((current) => {
                    const draft = new Set(current);
                    for (const user of users) {
                      if (next) draft.add(user.membership_id);
                      else draft.delete(user.membership_id);
                    }
                    return draft;
                  })
                }
                actions={userActions}
                can={{
                  update: canUpdateUsers,
                  remove: canRemoveUsers,
                  self: me?.membership_id ?? null,
                }}
              />
              <UserCards
                users={users}
                actions={userActions}
                can={{
                  update: canUpdateUsers,
                  remove: canRemoveUsers,
                  self: me?.membership_id ?? null,
                }}
              />
              <ClientsPagination
                page={page}
                pageSize={pageSize}
                total={total}
                onPage={(next) => setPaged({ token, page: next })}
                onPageSize={setPageSize}
              />
            </>
          )}
        </>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {canManageRoles && (
              <Button variant="primary" onClick={() => setRoleForm({ mode: "create" })}>
                <Plus size={16} strokeWidth={2.2} />
                Добавить
              </Button>
            )}
            <Button onClick={() => void reloadRoles()}>
              <RefreshCw size={14} strokeWidth={1.9} />
              Обновить
            </Button>
          </div>
          {roles.length === 0 ? (
            <Empty
              title="Роли пока не созданы"
              hint="Создайте роль и определите доступные разделы и действия."
              action={
                canManageRoles ? (
                  <Button variant="primary" onClick={() => setRoleForm({ mode: "create" })}>
                    <Plus size={15} strokeWidth={2.2} />
                    Добавить
                  </Button>
                ) : null
              }
            />
          ) : (
            <RolesTable
              roles={roles}
              catalog={catalog}
              actions={roleActions}
              canManage={canManageRoles}
            />
          )}
        </>
      )}

      {userForm && (
        <UserFormModal
          mode={userForm.mode}
          user={userForm.mode === "edit" ? userForm.user : undefined}
          roles={roles}
          branches={branches}
          maxRank={myRank}
          onClose={() => setUserForm(null)}
          onSaved={(message) => {
            setUserForm(null);
            void refresh();
            show("success", message);
          }}
        />
      )}

      {roleForm && catalog && (
        <RoleFormModal
          mode={roleForm.mode}
          role={roleForm.mode === "edit" ? roleForm.role : undefined}
          catalog={catalog}
          maxRank={myRank}
          onClose={() => setRoleForm(null)}
          onSaved={(message) => {
            setRoleForm(null);
            void reloadRoles();
            show("success", message);
          }}
        />
      )}

      {roleToDelete && catalog && (
        <RoleDeleteModal
          role={roleToDelete}
          roles={roles}
          catalog={catalog}
          maxRank={myRank}
          onClose={() => setRoleToDelete(null)}
          onDeleted={(message) => {
            setRoleToDelete(null);
            void refresh();
            show("success", message);
          }}
        />
      )}

      {dialog}
      <Toast toast={toast} onDismiss={dismiss} />
    </div>
  );
}

/** «Фильтр» — the narrowings that do not fit on the chip row. */
function UserFilter({
  roles,
  branches,
  roleKey,
  branchId,
  active,
  onRole,
  onBranch,
  onReset,
}: {
  roles: readonly AccessRole[];
  branches: readonly { id: string; name: string }[];
  roleKey: string;
  branchId: string;
  active: number;
  onRole: (next: string) => void;
  onBranch: (next: string) => void;
  onReset: () => void;
}) {
  return (
    <Popover
      align="end"
      dock
      label="Фильтр"
      className="w-[min(92vw,300px)] sm:w-[300px]"
      trigger={({ open, onClick, ref }) => (
        <Button ref={ref} onClick={onClick} aria-haspopup="dialog" aria-expanded={open}>
          <SlidersHorizontal size={15} strokeWidth={1.9} />
          Фильтр
          {active > 0 && (
            <span className="grid h-[18px] min-w-[18px] place-items-center rounded-full bg-solid px-1 text-[11px] font-semibold text-solid-fg">
              {active}
            </span>
          )}
        </Button>
      )}
    >
      {() => (
        <div className="flex flex-col">
          <div className="space-y-3 px-3.5 py-3">
            <Field label="Роль">
              <select value={roleKey} onChange={(event) => onRole(event.target.value)} className={FIELD}>
                <option value="">Все роли</option>
                {roles.map((role) => (
                  <option key={role.id} value={role.key}>
                    {role.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              label="Филиал"
              hint={branches.length === 0 ? "Филиалы появятся после импорта из внешней CRM." : undefined}
            >
              <select
                value={branchId}
                onChange={(event) => onBranch(event.target.value)}
                disabled={branches.length === 0}
                className={FIELD}
              >
                <option value="">Все филиалы</option>
                {branches.map((branch) => (
                  <option key={branch.id} value={branch.id}>
                    {branch.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <div className="ap-safe-b border-t border-line px-3.5 py-2.5">
            <button
              type="button"
              onClick={onReset}
              className="text-[12.5px] text-solid transition-colors hover:underline"
            >
              Сбросить
            </button>
          </div>
        </div>
      )}
    </Popover>
  );
}

function Empty({
  title,
  hint,
  action,
}: {
  title: string;
  hint: string;
  action: React.ReactNode;
}) {
  return (
    <div className="grid place-items-center rounded-[16px] border border-line bg-panel px-6 py-14 text-center shadow-panel">
      <div className="max-w-[420px]">
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-panel-subtle text-muted">
          <KeyRound size={26} strokeWidth={1.6} />
        </span>
        <h2 className="mt-3.5 text-[16px] font-semibold tracking-[-.01em] text-heading">{title}</h2>
        <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{hint}</p>
        {action && <div className="mt-4 flex flex-wrap items-center justify-center gap-2">{action}</div>}
      </div>
    </div>
  );
}

/**
 * The 403 a guarded route renders.
 *
 * A page rather than a redirect: bouncing somebody who typed a URL leaves them
 * guessing whether the section exists, and a redirect loop is the classic way
 * that goes wrong.
 */
export function NoAccess({ section }: { section?: string }) {
  return (
    <div className="grid place-items-center rounded-[16px] border border-line bg-panel px-6 py-16 text-center shadow-panel">
      <div className="max-w-[420px]">
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-panel-subtle text-muted">
          <ShieldOff size={26} strokeWidth={1.6} />
        </span>
        <h2 className="mt-3.5 text-[16px] font-semibold tracking-[-.01em] text-heading">Нет доступа</h2>
        <p className="mt-1.5 text-[13px] leading-relaxed text-muted">
          У вас нет прав для просмотра {section ? `раздела «${section}»` : "этого раздела"}. Обратитесь
          к администратору организации.
        </p>
      </div>
    </div>
  );
}
