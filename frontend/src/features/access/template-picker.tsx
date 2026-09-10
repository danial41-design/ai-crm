"use client";

import {
  Briefcase,
  Check,
  ChevronDown,
  Eye,
  GraduationCap,
  Shield,
  SlidersHorizontal,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { useMemo } from "react";
import { Popover } from "@/components/ui/overlay";
import type { PermissionCatalog, RoleTemplate } from "@/lib/contracts";

/* ==========================================================================
   «Шаблон роли».

   AlfaCRM calls this field «Интерфейс», which describes what it did there:
   picking one switched the user into a different application. Here it picks a
   starting point and nothing more — the role that gets saved is whatever the
   form holds afterwards, and the preset is not consulted again.

   That is the whole reason the dropdown shows a description rather than a bare
   name: the answer to "what does Менеджер mean" has to be visible at the moment
   of choosing, because after choosing there is nothing left to consult.
   ========================================================================== */

const ICONS: Record<string, LucideIcon> = {
  shield: Shield,
  briefcase: Briefcase,
  graduation: GraduationCap,
  user: UserRound,
  eye: Eye,
  sliders: SlidersHorizontal,
};

function iconFor(slug: string): LucideIcon {
  return ICONS[slug] ?? SlidersHorizontal;
}

export function TemplatePicker({
  catalog,
  value,
  onPick,
  disabled = false,
}: {
  catalog: PermissionCatalog;
  /** The chosen preset's key, or "" for a role that was built by hand. */
  value: string;
  onPick: (template: RoleTemplate) => void;
  disabled?: boolean;
}) {
  const chosen = catalog.templates.find((item) => item.key === value);
  const Icon = iconFor(chosen?.icon ?? "sliders");

  return (
    <Popover
      align="start"
      label="Шаблон роли"
      className="w-[min(92vw,420px)]"
      trigger={({ open, onClick, ref }) => (
        <button
          ref={ref}
          type="button"
          onClick={onClick}
          disabled={disabled}
          aria-haspopup="listbox"
          aria-expanded={open}
          className="flex h-[54px] w-full items-center gap-3 rounded-[10px] border border-line bg-panel px-3 text-left
                     transition-colors hover:bg-panel-hover disabled:cursor-not-allowed disabled:opacity-45"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[9px] bg-panel-subtle text-muted">
            <Icon size={16} strokeWidth={1.8} />
          </span>
          <span className="flex min-w-0 flex-1 flex-col leading-tight">
            <span className="truncate text-[13.5px] font-medium text-heading">
              {chosen ? chosen.label : "Не выбран"}
            </span>
            <span className="truncate text-[12px] text-muted">
              {chosen ? chosen.description : "Настройте разделы и права вручную"}
            </span>
          </span>
          <ChevronDown size={16} strokeWidth={1.9} className="shrink-0 text-faint" />
        </button>
      )}
    >
      {(close) => (
        <ul role="listbox" aria-label="Шаблон роли" className="flex flex-col p-1.5">
          {catalog.templates.map((template) => {
            const Row = iconFor(template.icon);
            const active = template.key === value;
            return (
              <li key={template.key}>
                <button
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => {
                    onPick(template);
                    close();
                  }}
                  className={`flex w-full items-center gap-3 rounded-[9px] px-2.5 py-2 text-left transition-colors
                              ${active ? "bg-selected" : "hover:bg-panel-hover"}`}
                >
                  <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[9px] bg-panel-subtle text-muted">
                    <Row size={16} strokeWidth={1.8} />
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col leading-tight">
                    <span className="truncate text-[13.5px] font-medium text-heading">
                      {template.label}
                    </span>
                    <span className="truncate text-[12px] text-muted">{template.description}</span>
                  </span>
                  {active && <Check size={16} strokeWidth={2.2} className="shrink-0 text-solid" />}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Popover>
  );
}

/**
 * «6 разделов · 28 прав», then the sections themselves.
 *
 * Counts alone are a shape, not a meaning. Naming the sections is what lets an
 * administrator recognise the role they meant to build without reading eighty
 * permission keys — and it reads the *current* form state, so it goes on being
 * true after the preset has been edited away from.
 */
export function AccessSummary({
  catalog,
  menuItems,
  permissions,
}: {
  catalog: PermissionCatalog;
  menuItems: readonly string[];
  permissions: readonly string[];
}) {
  const sections = useMemo(() => {
    // Empty means "not narrowed": every section the permissions already allow.
    const granted = new Set(permissions);
    const open = catalog.menu.filter((item) => granted.has(item.permission));
    if (menuItems.length === 0) return open;
    const chosen = new Set(menuItems);
    return open.filter((item) => chosen.has(item.key));
  }, [catalog.menu, menuItems, permissions]);

  return (
    <div className="rounded-[12px] border border-line bg-panel-subtle p-3">
      <p className="text-[12.5px] font-medium text-heading">
        {plural(sections.length, "раздел", "раздела", "разделов")}
        <span className="px-1.5 text-faint">·</span>
        {plural(permissions.length, "право", "права", "прав")}
      </p>
      {sections.length === 0 ? (
        <p className="mt-1.5 text-[12px] text-muted">
          Пока не выбрано ни одного раздела — сотрудник с этой ролью не увидит рабочих экранов.
        </p>
      ) : (
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {sections.map((item) => (
            <li
              key={item.key}
              className="rounded-full border border-line bg-panel px-2.5 py-[3px] text-[11.5px] text-fg"
            >
              {item.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** "1 раздел" / "2 раздела" / "5 разделов" — Russian needs all three forms. */
function plural(count: number, one: string, few: string, many: string): string {
  const mod100 = count % 100;
  const mod10 = count % 10;
  if (mod100 >= 11 && mod100 <= 14) return `${count} ${many}`;
  if (mod10 === 1) return `${count} ${one}`;
  if (mod10 >= 2 && mod10 <= 4) return `${count} ${few}`;
  return `${count} ${many}`;
}
