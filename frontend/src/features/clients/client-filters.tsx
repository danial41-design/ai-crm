"use client";

import { SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import { Button, Checkbox, FIELD, Field } from "@/components/ui/controls";
import { Popover } from "@/components/ui/overlay";
import type { Company, Member, Stage } from "@/lib/contracts";
import {
  EMPTY_FILTERS,
  MONTH_NAMES,
  NO_COMPANY,
  NO_OWNER,
  TOUCH_SCOPES,
  countActiveFilters,
  type ClientFilters,
  type NextContactFilter,
  type TouchScope,
} from "./model";
import type { CustomFieldDef } from "./use-clients";

const NEXT_CONTACT: ReadonlyArray<{ value: NextContactFilter; label: string }> = [
  { value: "any", label: "Не важно" },
  { value: "overdue", label: "Просрочено" },
  { value: "today", label: "Сегодня" },
  { value: "week", label: "Ближайшие 7 дней" },
  { value: "none", label: "Не назначено" },
];

/**
 * The filter panel.
 *
 * Edits a draft and commits it on «Применить», which is what makes the two
 * footer buttons mean anything — a panel that filtered on every keystroke would
 * leave «Применить» decorative. Every control here maps to a field the API
 * actually returns; there are no filters that quietly match everything, and no
 * «Филиал» or «Группа» because this backend stores neither.
 */
export function ClientFilterButton({
  filters,
  onApply,
  stages,
  owners,
  canReadMembers,
  companies,
  sources,
  customFields,
}: {
  filters: ClientFilters;
  onApply: (next: ClientFilters) => void;
  stages: readonly Stage[];
  owners: readonly Member[];
  canReadMembers: boolean;
  companies: readonly Company[];
  sources: readonly string[];
  customFields: readonly CustomFieldDef[];
}) {
  const active = countActiveFilters(filters);

  return (
    <Popover
      align="end"
      dock
      label="Фильтры клиентов"
      className="w-[min(92vw,380px)] sm:w-[380px]"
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
          stages={stages}
          owners={owners}
          canReadMembers={canReadMembers}
          companies={companies}
          sources={sources}
          customFields={customFields}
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
  stages,
  owners,
  canReadMembers,
  companies,
  sources,
  customFields,
}: {
  filters: ClientFilters;
  onApply: (next: ClientFilters) => void;
  stages: readonly Stage[];
  owners: readonly Member[];
  canReadMembers: boolean;
  companies: readonly Company[];
  sources: readonly string[];
  customFields: readonly CustomFieldDef[];
}) {
  // The panel is mounted fresh every time the popover opens, so seeding the
  // draft from the committed filters here is enough — there is no stale copy to
  // reconcile later.
  const [draft, setDraft] = useState<ClientFilters>(filters);

  const set = <K extends keyof ClientFilters>(key: K, value: ClientFilters[K]) =>
    setDraft((current) => ({ ...current, [key]: value }));

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onApply(draft);
      }}
      className="flex max-h-[inherit] flex-col"
    >
      <div className="max-h-[min(70vh,480px)] space-y-3 overflow-y-auto overscroll-contain p-3.5">
        <Field label="ФИО">
          <input
            className={FIELD}
            value={draft.name}
            placeholder="Часть имени или фамилии"
            onChange={(event) => set("name", event.target.value)}
          />
        </Field>

        <Field label="Телефон" hint="Сравнивается по цифрам — формат не важен.">
          <input
            className={FIELD}
            value={draft.phone}
            inputMode="tel"
            placeholder="701"
            onChange={(event) => set("phone", event.target.value)}
          />
        </Field>

        <Field label="Статус (этап воронки)">
          <select className={FIELD} value={draft.stageId} onChange={(event) => set("stageId", event.target.value)}>
            <option value="">Любой</option>
            {stages.map((stage) => (
              <option key={stage.id} value={stage.id}>
                {stage.name}
              </option>
            ))}
          </select>
        </Field>

        {canReadMembers && (
          <Field label="Ответственный">
            <select className={FIELD} value={draft.ownerId} onChange={(event) => set("ownerId", event.target.value)}>
              <option value="">Любой</option>
              <option value={NO_OWNER}>Не назначен</option>
              {owners.map((member) => (
                <option key={member.membership_id} value={member.membership_id}>
                  {member.full_name || member.email}
                </option>
              ))}
            </select>
          </Field>
        )}

        {companies.length > 0 && (
          <Field label="Организация">
            <select className={FIELD} value={draft.companyId} onChange={(event) => set("companyId", event.target.value)}>
              <option value="">Любая</option>
              <option value={NO_COMPANY}>Физ. лица</option>
              {companies.map((company) => (
                <option key={company.id} value={company.id}>
                  {company.name}
                </option>
              ))}
            </select>
          </Field>
        )}

        {sources.length > 0 && (
          <Field label="Источник">
            <select className={FIELD} value={draft.source} onChange={(event) => set("source", event.target.value)}>
              <option value="">Любой</option>
              {sources.map((source) => (
                <option key={source} value={source}>
                  {source}
                </option>
              ))}
            </select>
          </Field>
        )}

        <Field label="День рождения в месяце">
          <select className={FIELD} value={draft.birthMonth} onChange={(event) => set("birthMonth", event.target.value)}>
            <option value="">Любой</option>
            {MONTH_NAMES.map((month, index) => (
              <option key={month} value={String(index + 1).padStart(2, "0")}>
                {month}
              </option>
            ))}
          </select>
        </Field>

        <Field label="Следующий контакт">
          <select
            className={FIELD}
            value={draft.nextContact}
            onChange={(event) => set("nextContact", event.target.value as NextContactFilter)}
          >
            {NEXT_CONTACT.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>

        <Field label="Состояние AI-цепочки">
          <select
            className={FIELD}
            value={draft.touch}
            onChange={(event) => set("touch", event.target.value as TouchScope)}
          >
            {TOUCH_SCOPES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>

        <fieldset className="min-w-0">
          <legend className="mb-1.5 text-[12px] font-medium text-muted">Дата создания</legend>
          <div className="flex items-center gap-2">
            <input
              type="date"
              aria-label="Создан не раньше"
              value={draft.createdFrom}
              max={draft.createdTo || undefined}
              onChange={(event) => set("createdFrom", event.target.value)}
              className={FIELD}
            />
            <span className="shrink-0 text-[12px] text-faint">—</span>
            <input
              type="date"
              aria-label="Создан не позже"
              value={draft.createdTo}
              min={draft.createdFrom || undefined}
              onChange={(event) => set("createdTo", event.target.value)}
              className={FIELD}
            />
          </div>
        </fieldset>

        {customFields.map((field) => (
          <Field key={field.key} label={field.name}>
            {field.field_type === "select" || field.field_type === "boolean" ? (
              <select
                className={FIELD}
                value={draft.custom[field.key] ?? ""}
                onChange={(event) => set("custom", { ...draft.custom, [field.key]: event.target.value })}
              >
                <option value="">Любое</option>
                {(field.field_type === "boolean" ? ["true", "false"] : (field.config.options ?? [])).map((option) => (
                  <option key={option} value={option}>
                    {field.field_type === "boolean" ? (option === "true" ? "Да" : "Нет") : option}
                  </option>
                ))}
              </select>
            ) : (
              <input
                className={FIELD}
                value={draft.custom[field.key] ?? ""}
                placeholder="Точное совпадение"
                onChange={(event) => set("custom", { ...draft.custom, [field.key]: event.target.value })}
              />
            )}
          </Field>
        ))}

        <div className="flex flex-col gap-2.5 border-t border-line pt-3">
          <label className="flex cursor-pointer items-center gap-2.5 text-[13px] text-fg">
            <Checkbox checked={draft.hasPhone} onChange={(next) => set("hasPhone", next)} label="Только с телефоном" />
            Только с телефоном
          </label>
          <label className="flex cursor-pointer items-center gap-2.5 text-[13px] text-fg">
            <Checkbox checked={draft.hasEmail} onChange={(next) => set("hasEmail", next)} label="Только с email" />
            Только с email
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
