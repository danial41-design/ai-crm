"use client";

import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { Button, FIELD, Field } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { AccessRole, PermissionCatalog, RoleDeletion } from "@/lib/contracts";

/**
 * Удаление роли.
 *
 * Two dialogs in one, because they are the same decision at two levels of
 * consequence. A role nobody holds is a confirmation. A role seven people are
 * working under is a question — where do those seven go — and there is no
 * sensible default answer to pick for them, so the delete button stays inert
 * until somebody chooses.
 *
 * The whole operation is one request: the server reassigns and deletes inside a
 * single transaction, so a refusal at the last check leaves everyone on the role
 * they started on.
 */
export function RoleDeleteModal({
  role,
  roles,
  catalog,
  maxRank,
  onClose,
  onDeleted,
}: {
  role: AccessRole;
  roles: readonly AccessRole[];
  catalog: PermissionCatalog;
  maxRank: number;
  onClose: () => void;
  onDeleted: (message: string) => void;
}) {
  const inUse = role.users > 0;
  const candidates = roles.filter(
    (item) => item.id !== role.id && item.is_active && item.rank <= maxRank,
  );
  // Offered first when the role being removed was the way in: keeping somebody
  // able to administer the CRM is the check that will otherwise refuse the save.
  const administrative = candidates.filter(
    (item) => item.is_full_access || catalog.admin_access.every((key) => item.permissions.includes(key)),
  );
  const ordered = [...administrative, ...candidates.filter((item) => !administrative.includes(item))];

  const [replacement, setReplacement] = useState(ordered[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    if (busy) return;
    if (inUse && !replacement) {
      setError("Выберите роль, которую получат сотрудники.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const query = inUse ? `?reassign_to=${encodeURIComponent(replacement)}` : "";
      const result = await api<RoleDeletion>(`/access/roles/${role.id}${query}`, {
        method: "DELETE",
      });
      onDeleted(
        result.reassigned > 0
          ? `Роль удалена, сотрудников переназначено: ${result.reassigned}`
          : "Роль удалена",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось удалить роль.");
      setBusy(false);
    }
  }

  return (
    <Sheet
      title={inUse ? "Роль используется" : `Удалить роль «${role.name}»?`}
      className="sm:max-w-[480px]"
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            Отмена
          </Button>
          <Button
            variant="danger"
            busy={busy}
            disabled={inUse && !replacement}
            onClick={() => void remove()}
          >
            {inUse ? "Переназначить и удалить" : "Удалить"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {inUse ? (
          <>
            <p className="text-[13.5px] leading-relaxed text-fg">
              Роль «{role.name}» назначена {role.users}&nbsp;
              {plural(role.users, "пользователю", "пользователям", "пользователям")}. Перед
              удалением выберите, какую роль назначить этим сотрудникам.
            </p>
            <Field label="Новая роль">
              <select
                value={replacement}
                onChange={(event) => setReplacement(event.target.value)}
                className={FIELD}
              >
                {ordered.length === 0 && <option value="">Нет доступных ролей</option>}
                {ordered.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                    {administrative.includes(item) ? " — с админ-доступом" : ""}
                  </option>
                ))}
              </select>
            </Field>
          </>
        ) : (
          <p className="text-[13.5px] leading-relaxed text-fg">
            Это действие удалит настройки роли и её права. Отменить его нельзя.
          </p>
        )}

        {!role.removable && (
          <p
            role="alert"
            className="flex items-start gap-2.5 rounded-[10px] border border-warn-border bg-warn-soft p-3 text-[12.5px] text-fg"
          >
            <AlertTriangle size={16} strokeWidth={1.9} className="mt-px shrink-0 text-warn" />
            <span>
              Без этой роли в организации не останется сотрудника, который может управлять
              пользователями и ролями. Удаление будет отклонено — сначала дайте административный
              доступ кому-то ещё.
            </span>
          </p>
        )}

        {role.is_system && (
          <p className="flex items-start gap-2.5 rounded-[10px] border border-line bg-panel-subtle p-3 text-[12.5px] text-muted">
            <AlertTriangle size={16} strokeWidth={1.9} className="mt-px shrink-0 text-faint" />
            <span>
              Это стандартная роль — она была создана вместе с организацией. Заново она не
              появится: стандартные роли создаются только при регистрации.
            </span>
          </p>
        )}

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
  );
}

function plural(count: number, one: string, few: string, many: string): string {
  const mod100 = count % 100;
  const mod10 = count % 10;
  if (mod100 >= 11 && mod100 <= 14) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}
