"use client";

import { Plus, X } from "lucide-react";
import { FIELD } from "@/components/ui/controls";
import { normalizePhone } from "@/lib/phone";
import type { TeacherContact, TeacherContactKind } from "@/lib/contracts";
import { CONTACT_KINDS, isPhone } from "./model";

/* ==========================================================================
   The contacts block of the teacher form.

   Unlike a client's contacts, these are rows in their own table, so a teacher
   may hold two mobiles and each entry carries its own note ("личный",
   "рабочий"). The editor is therefore a plain ordered list — no per-type slot
   to compete for.
   ========================================================================== */

export function emptyContact(): TeacherContact {
  return { kind: "mobile", value: "", note: null };
}

/** Drops the blank rows the editor keeps around for typing into. */
export function cleanContacts(rows: readonly TeacherContact[]): TeacherContact[] {
  return rows
    .filter((row) => row.value.trim())
    .map((row) => ({
      kind: row.kind,
      value: isPhone(row.kind) ? normalizePhone(row.value) : row.value.trim(),
      note: row.note?.trim() ? row.note.trim() : null,
    }));
}

export function TeacherContactsEditor({
  rows,
  onChange,
}: {
  rows: readonly TeacherContact[];
  onChange: (next: TeacherContact[]) => void;
}) {
  const update = (index: number, patch: Partial<TeacherContact>) =>
    onChange(rows.map((row, position) => (position === index ? { ...row, ...patch } : row)));

  return (
    <div className="space-y-2">
      {rows.map((row, index) => {
        const meta = CONTACT_KINDS.find((item) => item.value === row.kind) ?? CONTACT_KINDS[0];
        return (
          <div key={index} className="flex items-start gap-2">
            <label className="w-[124px] shrink-0 sm:w-[150px]">
              <span className="sr-only">Тип контакта</span>
              <select
                value={row.kind}
                onChange={(event) => update(index, { kind: event.target.value as TeacherContactKind })}
                className={FIELD}
              >
                {CONTACT_KINDS.map((kind) => (
                  <option key={kind.value} value={kind.value}>
                    {kind.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="min-w-0 flex-1">
              <span className="sr-only">{meta.label}</span>
              <input
                value={row.value}
                onChange={(event) => update(index, { value: event.target.value })}
                onBlur={(event) =>
                  isPhone(row.kind) && update(index, { value: normalizePhone(event.target.value) })
                }
                type={meta.type}
                inputMode={meta.type === "tel" ? "tel" : undefined}
                placeholder={meta.placeholder}
                maxLength={320}
                className={FIELD}
              />
            </label>

            <label className="hidden min-w-0 flex-1 sm:block">
              <span className="sr-only">Примечание к контакту</span>
              <input
                value={row.note ?? ""}
                onChange={(event) => update(index, { note: event.target.value })}
                placeholder="Примечание"
                maxLength={160}
                className={FIELD}
              />
            </label>

            <button
              type="button"
              onClick={() => onChange(rows.filter((_, position) => position !== index))}
              disabled={rows.length === 1}
              aria-label={`Удалить контакт: ${meta.label}`}
              className="mt-[3px] grid h-[34px] w-[34px] shrink-0 place-items-center rounded-[9px] text-muted
                         transition-colors hover:bg-danger-soft hover:text-danger
                         disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-muted"
            >
              <X size={16} strokeWidth={2} />
            </button>
          </div>
        );
      })}

      <button
        type="button"
        onClick={() => onChange([...rows, emptyContact()])}
        className="inline-flex items-center gap-1.5 rounded-[8px] py-1 text-[12.5px] font-medium text-solid transition-colors hover:underline"
      >
        <Plus size={14} strokeWidth={2.2} />
        Добавить контакт
      </button>
    </div>
  );
}
