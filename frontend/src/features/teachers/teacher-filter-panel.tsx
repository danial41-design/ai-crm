"use client";

import { SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import { Button, Checkbox, FIELD, Field } from "@/components/ui/controls";
import { Popover } from "@/components/ui/overlay";
import type { Branch, Member } from "@/lib/contracts";
import { EMPTY_FILTERS, GENDERS, STATUSES, countActiveFilters, type TeacherFilters } from "./model";

/**
 * The filter panel.
 *
 * Edits a draft and commits it on «Применить», which is what makes the two
 * footer buttons mean anything. Every control maps to a parameter `GET /teachers`
 * acts on, so applying one narrows the query rather than the rendered page.
 */
export function TeacherFilterButton({
  filters,
  onApply,
  branches,
  managers,
  canReadMembers,
}: {
  filters: TeacherFilters;
  onApply: (next: TeacherFilters) => void;
  branches: readonly Branch[];
  managers: readonly Member[];
  canReadMembers: boolean;
}) {
  const active = countActiveFilters(filters);

  return (
    <Popover
      align="end"
      dock
      label="Фильтры педагогов"
      className="w-[min(92vw,360px)] sm:w-[360px]"
      trigger={({ open, onClick, ref }) => (
        <button
          ref={ref}
          type="button"
          onClick={onClick}
          aria-haspopup="dialog"
          aria-expanded={open}
          className={`inline-flex h-[34px] shrink-0 items-center gap-2 rounded-[10px] border px-3 text-[13px] font-medium transition-colors
                      ${active > 0 || open
                        ? "border-info-border bg-info-soft text-solid"
                        : "border-line bg-panel text-fg hover:bg-panel-hover"}`}
        >
          <SlidersHorizontal size={15} strokeWidth={1.9} />
          Фильтр
          {active > 0 && (
            <span className="grid h-[17px] min-w-[17px] place-items-center rounded-full bg-solid px-1 text-[10.5px] font-semibold text-solid-fg">
              {active}
            </span>
          )}
        </button>
      )}
    >
      {(close) => (
        <FilterPanel
          filters={filters}
          branches={branches}
          managers={managers}
          canReadMembers={canReadMembers}
          onApply={(next) => {
            onApply(next);
            close();
          }}
        />
      )}
    </Popover>
  );
}

function FilterPanel({
  filters,
  onApply,
  branches,
  managers,
  canReadMembers,
}: {
  filters: TeacherFilters;
  onApply: (next: TeacherFilters) => void;
  branches: readonly Branch[];
  managers: readonly Member[];
  canReadMembers: boolean;
}) {
  // Mounted fresh each time the popover opens, so seeding from the committed
  // filters here is enough — there is no stale copy to reconcile later.
  const [draft, setDraft] = useState<TeacherFilters>(filters);
  const set = <K extends keyof TeacherFilters>(key: K, value: TeacherFilters[K]) =>
    setDraft((current) => ({ ...current, [key]: value }));

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onApply(draft);
      }}
      className="flex max-h-[inherit] flex-col"
    >
      <div className="max-h-[min(70vh,460px)] space-y-3 overflow-y-auto overscroll-contain p-3.5">
        <Field label="ФИО" hint="Ищет также по телефону и email.">
          <input
            className={FIELD}
            value={draft.name}
            placeholder="Часть имени или фамилии"
            onChange={(event) => set("name", event.target.value)}
          />
        </Field>

        <Field label="Пол">
          <select className={FIELD} value={draft.gender} onChange={(event) => set("gender", event.target.value)}>
            <option value="">Любой</option>
            {GENDERS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </Field>

        {branches.length > 0 && (
          <Field label="Филиал">
            <select className={FIELD} value={draft.branchId} onChange={(event) => set("branchId", event.target.value)}>
              <option value="">Любой</option>
              {branches.map((branch) => (
                <option key={branch.id} value={branch.id}>
                  {branch.name}
                </option>
              ))}
            </select>
          </Field>
        )}

        {canReadMembers && (
          <Field label="Ответственный">
            <select className={FIELD} value={draft.managerId} onChange={(event) => set("managerId", event.target.value)}>
              <option value="">Любой</option>
              {managers.map((member) => (
                <option key={member.membership_id} value={member.membership_id}>
                  {member.full_name || member.email}
                </option>
              ))}
            </select>
          </Field>
        )}

        <Field label="Статус">
          <select className={FIELD} value={draft.status} onChange={(event) => set("status", event.target.value)}>
            <option value="">Любой</option>
            {STATUSES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </Field>

        <fieldset className="min-w-0">
          <legend className="mb-1.5 text-[12px] font-medium text-muted">Дата рождения</legend>
          <div className="flex items-center gap-2">
            <input
              type="date"
              aria-label="Родился не раньше"
              value={draft.bornFrom}
              max={draft.bornTo || undefined}
              onChange={(event) => set("bornFrom", event.target.value)}
              className={FIELD}
            />
            <span className="shrink-0 text-[12px] text-faint">—</span>
            <input
              type="date"
              aria-label="Родился не позже"
              value={draft.bornTo}
              min={draft.bornFrom || undefined}
              onChange={(event) => set("bornTo", event.target.value)}
              className={FIELD}
            />
          </div>
        </fieldset>

        <div className="border-t border-line pt-3">
          <label className="flex cursor-pointer items-center gap-2.5 text-[13px] text-fg">
            <Checkbox checked={draft.hasPhone} onChange={(next) => set("hasPhone", next)} label="Только с телефоном" />
            Только с телефоном
          </label>
        </div>
      </div>

      <div className="ap-safe-b flex shrink-0 items-center justify-between gap-2 border-t border-line bg-panel px-3.5 py-3">
        <Button variant="ghost" size="sm" onClick={() => onApply(EMPTY_FILTERS)}>
          Сбросить
        </Button>
        <Button type="submit" variant="primary" size="sm">
          Применить
        </Button>
      </div>
    </form>
  );
}
