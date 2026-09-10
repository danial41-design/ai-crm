"use client";

import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { Button, FIELD, Field, Pill } from "@/components/ui/controls";
import { ConfirmDialog } from "@/components/ui/confirm";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { AccessRole, PermissionCatalog, RoleTemplate } from "@/lib/contracts";
import { MenuPicker, PermissionTree } from "./permission-tree";
import { AccessSummary, TemplatePicker } from "./template-picker";

/**
 * Создать / редактировать роль.
 *
 * Every role is editable here, «Владелец» included. The only thing the form
 * refuses to let happen is the organization losing its last way in, and that is
 * checked against the rights themselves rather than against a role's name — the
 * warning below appears for whichever role currently holds them.
 *
 * A preset fills the form in and is then forgotten. Switching preset after manual
 * edits asks first, because the new one replaces both lists wholesale and the
 * work being discarded is not visible from the dropdown.
 */
export function RoleFormModal({
  mode,
  role,
  catalog,
  maxRank,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  role?: AccessRole;
  catalog: PermissionCatalog;
  /** The caller's own seniority — a role above it cannot be written. */
  maxRank: number;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const editing = mode === "edit" && role !== undefined;

  const [name, setName] = useState(role?.name ?? "");
  const [rank, setRank] = useState(String(role?.rank ?? Math.min(300, maxRank)));
  const [template, setTemplate] = useState(role?.template ?? "");
  const [menuItems, setMenuItems] = useState<string[]>(role?.menu_items ?? []);
  const [permissions, setPermissions] = useState<string[]>(
    // The owner holds `*`; showing it as "every nameable right" is what the tree
    // can render, and saving that back is what the wildcard already means.
    role?.is_full_access
      ? catalog.groups.flatMap((group) => group.permissions.map((item) => item.key))
      : (role?.permissions ?? []),
  );
  /** Set the moment the sections or the rights are touched by hand. Only then is
   *  switching preset destructive enough to be worth interrupting for. */
  const [edited, setEdited] = useState(false);
  const [pending, setPending] = useState<RoleTemplate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const holdsAdminAccess = catalog.admin_access.every((key) => permissions.includes(key));
  // `removable` is the server's own answer to "would anyone still be able to
  // administer the CRM without this role" — counted over people, not over roles,
  // because a role granting administration that nobody holds is not a way back
  // in. Recomputing that here from the roles list would get it wrong.
  const strandsOrganization = editing && !role.removable && !holdsAdminAccess;

  function apply(next: RoleTemplate) {
    setTemplate(next.key);
    setRank(String(Math.min(next.rank, maxRank)));
    setMenuItems([...next.menu_items]);
    setPermissions([...next.permissions]);
    setEdited(false);
  }

  function pick(next: RoleTemplate) {
    if (edited && next.key !== template) setPending(next);
    else apply(next);
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!name.trim()) {
      setError("Укажите название роли.");
      return;
    }
    const level = Number(rank);
    if (!Number.isFinite(level) || level < 1 || level > 1000) {
      setError("Уровень доступа — число от 1 до 1000.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const body = {
        name: name.trim(),
        rank: level,
        template: template || null,
        menu_items: menuItems,
        permissions,
      };
      if (editing) {
        await api(`/access/roles/${role.id}`, { method: "PATCH", body: JSON.stringify(body) });
        onSaved(`Роль «${name.trim()}» обновлена`);
      } else {
        await api("/access/roles", { method: "POST", body: JSON.stringify(body) });
        onSaved(`Роль «${name.trim()}» создана`);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить роль.");
      setBusy(false);
    }
  }

  return (
    <>
      <form onSubmit={submit} className="contents">
        <Sheet
          title={editing ? "Редактировать роль" : "Создать роль"}
          subtitle="Определите, какие разделы видит сотрудник и что он может в них делать."
          className="sm:max-w-[860px]"
          onClose={onClose}
          headerAside={
            role?.is_system ? (
              <Pill tone="quiet">Стандартная</Pill>
            ) : editing ? (
              <Pill tone="info">Пользовательская</Pill>
            ) : null
          }
          footer={
            <>
              <Button onClick={onClose} disabled={busy}>
                Отмена
              </Button>
              <Button type="submit" variant="primary" busy={busy}>
                {editing ? "Сохранить" : "Создать роль"}
              </Button>
            </>
          }
        >
          <div className="space-y-5">
            <div className="grid gap-3.5 sm:grid-cols-2">
              <Field label="Название *">
                <input
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  required
                  maxLength={120}
                  autoFocus
                  placeholder="Например, Менеджер по продажам"
                  className={FIELD}
                />
              </Field>
              <Field
                label="Уровень"
                hint={`Чем выше, тем старше роль. Ваш максимум — ${maxRank}.`}
              >
                <input
                  value={rank}
                  onChange={(event) => setRank(event.target.value)}
                  inputMode="numeric"
                  className={FIELD}
                />
              </Field>
            </div>

            <Field
              label="Шаблон роли"
              hint="Готовый набор доступа. После выбора все настройки можно изменить вручную."
            >
              <TemplatePicker catalog={catalog} value={template} onPick={pick} />
            </Field>

            <AccessSummary catalog={catalog} menuItems={menuItems} permissions={permissions} />

            {role?.is_system && (
              <p className="rounded-[10px] border border-line bg-panel-subtle p-3 text-[12.5px] text-muted">
                «Стандартная» значит только то, что роль была создана вместе с организацией.
                Её можно переименовать, изменить, скопировать и удалить.
              </p>
            )}

            {strandsOrganization && (
              <p
                role="alert"
                className="flex items-start gap-2.5 rounded-[10px] border border-warn-border bg-warn-soft p-3 text-[12.5px] text-fg"
              >
                <AlertTriangle size={16} strokeWidth={1.9} className="mt-px shrink-0 text-warn" />
                <span>
                  Это единственная роль с полным доступом к управлению пользователями и ролями.
                  Если снять эти права, организация останется без администратора — сохранение
                  будет отклонено. Сначала дайте административный доступ другой роли.
                </span>
              </p>
            )}

            <section>
              <h3 className="mb-2 text-[13px] font-semibold tracking-[-.01em] text-heading">
                Доступ к разделам
              </h3>
              <MenuPicker
                catalog={catalog}
                value={menuItems}
                onChange={(next) => {
                  setMenuItems(next);
                  setEdited(true);
                }}
              />
            </section>

            <section>
              <h3 className="mb-2 text-[13px] font-semibold tracking-[-.01em] text-heading">
                Доступные права
              </h3>
              <PermissionTree
                catalog={catalog}
                value={permissions}
                onChange={(next) => {
                  setPermissions(next);
                  setEdited(true);
                }}
              />
            </section>

            {error && (
              <p
                role="alert"
                className="rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger"
              >
                {error}
              </p>
            )}
          </div>
        </Sheet>
      </form>

      {pending && (
        <ConfirmDialog
          request={{
            title: "Применить новый шаблон?",
            body: (
              <>
                Текущие настройки разделов и прав будут заменены настройками шаблона «
                {pending.label}».
              </>
            ),
            confirmLabel: "Применить",
            onConfirm: () => apply(pending),
          }}
          onClose={() => setPending(null)}
        />
      )}
    </>
  );
}
