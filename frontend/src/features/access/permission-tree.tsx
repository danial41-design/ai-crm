"use client";

import { ChevronRight, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Checkbox } from "@/components/ui/controls";
import type { PermissionCatalog } from "@/lib/contracts";

/* ==========================================================================
   «Доступные права».

   Eighty-odd switches is a wall, so the tree does three things to make it
   answerable: groups collapse, a search narrows to what was typed, and each
   group carries its own select-all with a real indeterminate state.

   Dependencies are applied here as they are on save: granting "Удаление
   клиента" without "Просмотр клиентов" produces a role that can delete a card
   it cannot open, so the read is turned on with it. The backend re-applies the
   same rule — this is the explanation, not the enforcement.
   ========================================================================== */

export function PermissionTree({
  catalog,
  value,
  onChange,
  disabled = false,
}: {
  catalog: PermissionCatalog;
  value: readonly string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}) {
  const [query, setQuery] = useState("");
  // Every group starts closed, and this is a performance decision as much as a
  // visual one: expanded, the tree is 87 rows of roughly ten nodes each, and
  // building them all in the frame the dialog's open animation starts is what
  // made that animation stutter. Closed, the dialog mounts a fraction of that
  // and the counter in each header still says where the granted rights are.
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const granted = useMemo(() => new Set(value), [value]);

  const needle = query.trim().toLocaleLowerCase("ru-RU");
  const groups = useMemo(() => {
    if (!needle) return catalog.groups;
    return catalog.groups
      .map((group) => ({
        ...group,
        permissions: group.permissions.filter(
          (permission) =>
            permission.label.toLocaleLowerCase("ru-RU").includes(needle) ||
            permission.key.includes(needle) ||
            group.label.toLocaleLowerCase("ru-RU").includes(needle),
        ),
      }))
      .filter((group) => group.permissions.length > 0);
  }, [catalog.groups, needle]);

  /** Adds whatever the chosen keys cannot work without, to a fixed point. */
  function withDependencies(keys: Set<string>): string[] {
    let changed = true;
    while (changed) {
      changed = false;
      for (const key of [...keys]) {
        const implied = catalog.implies[key];
        if (implied && !keys.has(implied)) {
          keys.add(implied);
          changed = true;
        }
      }
    }
    return [...keys].sort();
  }

  /** Removing a read takes with it everything that depended on it — otherwise
   *  the next save would silently put the read back and the click would look
   *  like it did nothing. */
  function withoutDependents(keys: Set<string>, removed: string): string[] {
    let changed = true;
    while (changed) {
      changed = false;
      for (const key of [...keys]) {
        const implied = catalog.implies[key];
        if (implied && !keys.has(implied)) {
          keys.delete(key);
          changed = true;
        }
      }
    }
    keys.delete(removed);
    return [...keys].sort();
  }

  const toggle = (key: string, next: boolean) => {
    const draft = new Set(granted);
    if (next) {
      draft.add(key);
      onChange(withDependencies(draft));
    } else {
      draft.delete(key);
      onChange(withoutDependents(draft, key));
    }
  };

  const toggleGroup = (keys: string[], next: boolean) => {
    const draft = new Set(granted);
    if (next) {
      for (const key of keys) draft.add(key);
      onChange(withDependencies(draft));
    } else {
      for (const key of keys) draft.delete(key);
      onChange(withoutDependents(draft, ""));
    }
  };

  const allKeys = catalog.groups.flatMap((group) => group.permissions.map((item) => item.key));
  const readKeys = allKeys.filter((key) => key.endsWith(".read") || key === "ai.use");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative flex min-w-0 flex-1 items-center">
          <span className="sr-only">Поиск по правам</span>
          <Search size={15} strokeWidth={1.9} className="pointer-events-none absolute left-3 text-faint" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Поиск по правам…"
            className="h-[34px] w-full min-w-0 rounded-[10px] border border-line bg-panel pl-9 pr-3 text-[13px] text-fg outline-none transition-colors placeholder:text-faint focus:border-line-strong"
          />
        </label>
        {!disabled && (
          <div className="flex shrink-0 items-center gap-1.5">
            <Preset label="Только просмотр" onClick={() => onChange(withDependencies(new Set(readKeys)))} />
            <Preset label="Все права" onClick={() => onChange(withDependencies(new Set(allKeys)))} />
            <Preset label="Снять все" onClick={() => onChange([])} />
          </div>
        )}
      </div>

      {groups.length === 0 ? (
        <p className="rounded-[10px] border border-line bg-panel-subtle p-3 text-[12.5px] text-muted">
          По запросу «{query}» прав не найдено.
        </p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {groups.map((group) => {
            const keys = group.permissions.map((item) => item.key);
            const chosen = keys.filter((key) => granted.has(key));
            const all = chosen.length === keys.length && keys.length > 0;
            const some = chosen.length > 0 && !all;
            // While searching every matching group stays open: hiding a result
            // the user just searched for behind a closed header hides the answer.
            const open = Boolean(needle) || expanded.has(group.key);
            return (
              <li key={group.key} className="overflow-hidden rounded-[12px] border border-line bg-panel">
                <div className="flex items-center gap-2 bg-panel-subtle px-3 py-2">
                  <button
                    type="button"
                    onClick={() =>
                      setExpanded((current) => {
                        const draft = new Set(current);
                        if (draft.has(group.key)) draft.delete(group.key);
                        else draft.add(group.key);
                        return draft;
                      })
                    }
                    aria-expanded={open}
                    className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                  >
                    <ChevronRight
                      size={15}
                      strokeWidth={2.2}
                      className={`shrink-0 text-muted transition-transform ${open ? "rotate-90" : ""}`}
                    />
                    <span className="truncate text-[13px] font-medium text-heading">{group.label}</span>
                    <span className="shrink-0 text-[11.5px] text-faint">
                      {chosen.length}/{keys.length}
                    </span>
                  </button>
                  {!disabled && (
                    <label className="flex shrink-0 cursor-pointer items-center gap-1.5 text-[11.5px] text-muted">
                      <Checkbox
                        checked={all}
                        indeterminate={some}
                        onChange={(next) => toggleGroup(keys, next)}
                        label={`Выбрать все: ${group.label}`}
                      />
                      Все
                    </label>
                  )}
                </div>
                {open && (
                  <ul className="grid gap-0.5 p-1.5 sm:grid-cols-2">
                    {group.permissions.map((permission) => (
                      <li key={permission.key}>
                        <label
                          className={`flex items-center gap-2.5 rounded-[9px] px-2 py-[7px] text-[13px] transition-colors
                                      ${disabled ? "text-muted" : "cursor-pointer text-fg hover:bg-selected"}`}
                          title={permission.key}
                        >
                          <Checkbox
                            checked={granted.has(permission.key)}
                            onChange={(next) => !disabled && toggle(permission.key, next)}
                            label={permission.label}
                          />
                          <span className="min-w-0 truncate">{permission.label}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function Preset({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="h-[30px] shrink-0 rounded-[9px] border border-line bg-panel px-2.5 text-[12px] font-medium text-muted transition-colors hover:bg-panel-hover hover:text-fg"
    >
      {label}
    </button>
  );
}

/** «Пункты меню» — which sections the role may open at all. */
export function MenuPicker({
  catalog,
  value,
  onChange,
  disabled = false,
}: {
  catalog: PermissionCatalog;
  value: readonly string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}) {
  const chosen = new Set(value);
  // Empty means "not narrowed" — every section the permissions already allow.
  const everything = chosen.size === 0;

  const toggle = (key: string, next: boolean) => {
    const draft = new Set(everything ? catalog.menu.map((item) => item.key) : chosen);
    if (next) draft.add(key);
    else draft.delete(key);
    onChange(draft.size === catalog.menu.length ? [] : [...draft]);
  };

  return (
    <div className="space-y-2">
      <p className="text-[12px] text-faint">
        {everything
          ? "Открыты все разделы, доступные по правам роли."
          : `Выбрано разделов: ${chosen.size} из ${catalog.menu.length}.`}
      </p>
      <ul className="grid gap-0.5 sm:grid-cols-2 lg:grid-cols-3">
        {catalog.menu.map((item) => (
          <li key={item.key}>
            <label
              className={`flex items-center gap-2.5 rounded-[9px] px-2 py-[7px] text-[13px] transition-colors
                          ${disabled ? "text-muted" : "cursor-pointer text-fg hover:bg-selected"}`}
            >
              <Checkbox
                checked={everything || chosen.has(item.key)}
                onChange={(next) => !disabled && toggle(item.key, next)}
                label={item.label}
              />
              <span className="min-w-0 truncate">{item.label}</span>
            </label>
          </li>
        ))}
      </ul>
    </div>
  );
}
