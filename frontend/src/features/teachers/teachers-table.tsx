"use client";

import {
  ArchiveRestore,
  Archive,
  CalendarDays,
  CalendarPlus,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  ChevronUp,
  Pencil,
  Trash2,
  UserRound,
} from "lucide-react";
import { shortName } from "@/components/layout/session";
import { Avatar, Checkbox, Pill, Skeleton } from "@/components/ui/controls";
import { Menu, type MenuItem } from "@/components/ui/overlay";
import { formatPhone } from "@/lib/phone";
import { COLUMNS, type ColumnKey } from "./columns";
import type { Branch, Member, Teacher } from "@/lib/contracts";
import {
  ageFrom,
  contactLabel,
  formatAge,
  formatDate,
  genderShort,
  isPhone,
  nextSort,
  statusOf,
  type Sort,
  type SortKey,
} from "./model";

/* ==========================================================================
   The teacher roster.

   A table on desktop, cards on phones — the same split the client list uses, so
   the two sections behave identically on a narrow screen. Sorting is a request
   to the server, not a client-side reorder: only one page is in the browser, and
   reordering it alone would sort twenty rows out of a hundred.
   ========================================================================== */

export type RowActions = {
  onOpen: (teacher: Teacher) => void;
  onEdit: (teacher: Teacher) => void;
  onSchedule: (teacher: Teacher) => void;
  onAssignLesson: (teacher: Teacher) => void;
  onArchive: (teacher: Teacher, archived: boolean) => void;
  onDelete: (teacher: Teacher) => void;
};

function actionsFor(teacher: Teacher, actions: RowActions): Array<MenuItem | "separator"> {
  const archived = teacher.status === "ARCHIVED";
  return [
    { label: "Открыть", icon: <UserRound size={15} strokeWidth={1.8} />, onSelect: () => actions.onOpen(teacher) },
    { label: "Редактировать", icon: <Pencil size={15} strokeWidth={1.8} />, onSelect: () => actions.onEdit(teacher) },
    { label: "Расписание", icon: <CalendarDays size={15} strokeWidth={1.8} />, onSelect: () => actions.onSchedule(teacher) },
    {
      label: "Назначить урок",
      icon: <CalendarPlus size={15} strokeWidth={1.8} />,
      onSelect: () => actions.onAssignLesson(teacher),
    },
    "separator",
    archived
      ? {
          label: "Восстановить",
          icon: <ArchiveRestore size={15} strokeWidth={1.8} />,
          onSelect: () => actions.onArchive(teacher, false),
        }
      : {
          label: "Архивировать",
          icon: <Archive size={15} strokeWidth={1.8} />,
          onSelect: () => actions.onArchive(teacher, true),
        },
    {
      label: "Удалить",
      icon: <Trash2 size={15} strokeWidth={1.8} />,
      danger: true,
      onSelect: () => actions.onDelete(teacher),
    },
  ];
}

function RowMenu({ teacher, actions, className = "" }: { teacher: Teacher; actions: RowActions; className?: string }) {
  return (
    <Menu
      align="end"
      label={`Действия: ${teacher.full_name}`}
      items={actionsFor(teacher, actions)}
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
          aria-label={`Действия: ${teacher.full_name}`}
          className={`grid h-8 w-8 place-items-center rounded-[8px] text-muted transition-colors hover:bg-panel-hover hover:text-fg ${open ? "bg-panel-hover text-fg" : ""} ${className}`}
        >
          <span aria-hidden="true" className="text-[17px] leading-none">⋯</span>
        </button>
      )}
    />
  );
}

/** The teacher's colour, shown as the strip a schedule would paint with. */
function ColorMark({ color }: { color: string | null }) {
  if (!color) return null;
  return (
    <span
      aria-hidden="true"
      style={{ backgroundColor: color }}
      className="h-[30px] w-[3px] shrink-0 rounded-full"
    />
  );
}

function Contacts({ teacher }: { teacher: Teacher }) {
  const phone = teacher.contacts.find((item) => isPhone(item.kind));
  const email = teacher.contacts.find((item) => item.kind === "email");
  if (!phone && !email) return <span className="text-[12.5px] text-faint">Нет контактов</span>;
  return (
    <span className="flex min-w-0 flex-col leading-tight">
      {phone && (
        <span className="truncate text-[13px] text-fg" title={contactLabel(phone.kind)}>
          {formatPhone(phone.value)}
        </span>
      )}
      {email && <span className="truncate text-[12px] text-muted">{email.value}</span>}
    </span>
  );
}

function BranchNames({ ids, branches }: { ids: string[]; branches: readonly Branch[] }) {
  if (ids.length === 0) return <span className="text-[12.5px] text-faint">—</span>;
  const names = ids.map((id) => branches.find((branch) => branch.id === id)?.name ?? `#${id}`);
  return (
    <span className="truncate text-[13px] text-fg" title={names.join(", ")}>
      {names.join(", ")}
    </span>
  );
}

/** The body of one chosen column. Everything here reads a real field; a column
 *  whose value is absent prints "—" rather than being quietly dropped. */
function Cell({
  column,
  teacher,
  branches,
  owner,
}: {
  column: ColumnKey;
  teacher: Teacher;
  branches: readonly Branch[];
  owner: Member | undefined;
}) {
  switch (column) {
    case "id":
      // The other CRM's id when the teacher came from an import — that is the
      // number an operator recognises. Otherwise a short form of our own uuid.
      return (
        <span className="truncate font-mono text-[12px] text-faint" title={teacher.id}>
          {teacher.external_id ?? teacher.id.slice(0, 8)}
        </span>
      );
    case "photo":
      return <Avatar name={teacher.full_name} size={34} src={teacher.avatar_url} />;
    case "gender":
      return <span className="text-[13px] text-fg">{genderShort(teacher.gender)}</span>;
    case "birth": {
      const age = ageFrom(teacher.birth_date);
      return (
        <span className="flex min-w-0 flex-col leading-tight">
          <span className="truncate text-[13px] text-fg">{formatDate(teacher.birth_date)}</span>
          {age !== null && <span className="text-[11.5px] text-faint">{formatAge(age)}</span>}
        </span>
      );
    }
    case "qualification":
      return (
        <span className="truncate text-[13px] text-fg" title={teacher.qualification ?? undefined}>
          {teacher.qualification || <span className="text-faint">—</span>}
        </span>
      );
    case "contacts":
      return <Contacts teacher={teacher} />;
    case "hired":
      return <span className="text-[13px] text-fg">{formatDate(teacher.hired_at)}</span>;
    case "note":
      return (
        <span className="truncate text-[13px] text-muted" title={teacher.note ?? undefined}>
          {teacher.note || <span className="text-faint">—</span>}
        </span>
      );
    case "branches":
      return <BranchNames ids={teacher.branch_ids} branches={branches} />;
    case "owner":
      return (
        <span className="truncate text-[13px] text-fg">
          {owner ? shortName(owner) : <span className="text-faint">Не назначен</span>}
        </span>
      );
    default: {
      const status = statusOf(teacher.status);
      return <Pill tone={status.tone}>{status.label}</Pill>;
    }
  }
}

const HEAD = "whitespace-nowrap px-3 py-2 text-left text-[12px] font-medium text-faint";

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string;
  sortKey: SortKey;
  sort: Sort;
  onSort: (next: Sort) => void;
}) {
  const active = sort?.key === sortKey ? sort.dir : null;
  const Icon = active === "asc" ? ChevronUp : active === "desc" ? ChevronDown : ChevronsUpDown;
  return (
    <button
      type="button"
      onClick={() => onSort(nextSort(sort, sortKey))}
      aria-label={`Сортировать по «${label}»`}
      className={`-mx-1 inline-flex max-w-full items-center gap-1 rounded-[6px] px-1 py-0.5 transition-colors hover:text-fg ${active ? "text-fg" : ""}`}
    >
      <span className="truncate">{label}</span>
      <Icon size={13} strokeWidth={2} className={`shrink-0 ${active ? "opacity-100" : "opacity-45"}`} />
    </button>
  );
}

export function TeachersTable({
  teachers,
  columns,
  branches,
  byMembership,
  selected,
  sort,
  onSort,
  onSelect,
  onSelectAll,
  actions,
}: {
  teachers: readonly Teacher[];
  /** Chosen data columns, in `COLUMNS` order. */
  columns: readonly ColumnKey[];
  branches: readonly Branch[];
  byMembership: Map<string, Member>;
  selected: ReadonlySet<string>;
  sort: Sort;
  onSort: (next: Sort) => void;
  onSelect: (id: string, next: boolean) => void;
  onSelectAll: (next: boolean) => void;
  actions: RowActions;
}) {
  const shown = COLUMNS.filter((column) => columns.includes(column.key));
  const allSelected = teachers.length > 0 && teachers.every((item) => selected.has(item.id));
  const someSelected = !allSelected && teachers.some((item) => selected.has(item.id));
  // The name column absorbs the slack but never shrinks below a readable width;
  // past that the frame scrolls rather than truncating every teacher to "Абаева …".
  const minWidth = 46 + 232 + 52 + shown.reduce((total, column) => total + column.width, 0);

  return (
    // `contain: paint` for the same reason as the client table: a table wider
    // than its frame otherwise leaks its width onto the document's own scroll.
    <div className="hidden overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel [contain:paint] md:block">
      <div className="overflow-x-auto overscroll-x-contain">
        <table className="w-full table-fixed border-collapse" style={{ minWidth }}>
          <caption className="sr-only">Педагоги</caption>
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
              <th scope="col" className={HEAD}>
                <SortHeader label="Педагог" sortKey="full_name" sort={sort} onSort={onSort} />
              </th>
              {shown.map((column) => (
                <th key={column.key} scope="col" className={HEAD} style={{ width: column.width }}>
                  {column.sort ? (
                    <SortHeader label={column.label} sortKey={column.sort} sort={sort} onSort={onSort} />
                  ) : (
                    column.label
                  )}
                </th>
              ))}
              <th scope="col" className="w-[52px] px-2 py-2">
                <span className="sr-only">Действия</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {teachers.map((teacher) => {
              const picked = selected.has(teacher.id);
              const owner = teacher.responsible_membership_id
                ? byMembership.get(teacher.responsible_membership_id)
                : undefined;
              return (
                <tr
                  key={teacher.id}
                  onClick={() => actions.onOpen(teacher)}
                  className={`h-[68px] cursor-pointer border-b border-line transition-colors last:border-b-0
                              ${picked ? "bg-info-soft" : "hover:bg-panel-subtle"}`}
                >
                  <td className="px-3" onClick={(event) => event.stopPropagation()}>
                    <Checkbox
                      checked={picked}
                      onChange={(next) => onSelect(teacher.id, next)}
                      label={`Выбрать ${teacher.full_name}`}
                    />
                  </td>
                  <td className="px-3">
                    <span className="flex min-w-0 items-center gap-2.5">
                      <ColorMark color={teacher.color} />
                      <Avatar name={teacher.full_name} size={34} />
                      <span className="flex min-w-0 flex-col leading-tight">
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            actions.onOpen(teacher);
                          }}
                          className="truncate text-left text-[13.5px] font-medium tracking-[-.01em] text-heading hover:underline"
                        >
                          {teacher.full_name}
                        </button>
                        {teacher.note && <span className="truncate text-[12px] text-muted">{teacher.note}</span>}
                      </span>
                    </span>
                  </td>
                  {shown.map((column) => (
                    <td key={column.key} className="px-3">
                      <Cell column={column.key} teacher={teacher} branches={branches} owner={owner} />
                    </td>
                  ))}
                  <td className="px-2" onClick={(event) => event.stopPropagation()}>
                    <RowMenu teacher={teacher} actions={actions} />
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

export function TeacherCards({
  teachers,
  selected,
  onSelect,
  actions,
  selecting,
}: {
  teachers: readonly Teacher[];
  selected: ReadonlySet<string>;
  onSelect: (id: string, next: boolean) => void;
  actions: RowActions;
  selecting: boolean;
}) {
  return (
    <ul className="flex flex-col gap-2 md:hidden">
      {teachers.map((teacher) => {
        const picked = selected.has(teacher.id);
        const status = statusOf(teacher.status);
        const phone = teacher.contacts.find((item) => isPhone(item.kind));
        return (
          <li key={teacher.id}>
            <div
              className={`flex items-center gap-3 rounded-[14px] border bg-panel p-3 shadow-panel transition-colors
                          ${picked ? "border-info-border bg-info-soft" : "border-line"}`}
            >
              {selecting ? (
                <span className="grid h-11 w-11 shrink-0 place-items-center">
                  <Checkbox
                    checked={picked}
                    onChange={(next) => onSelect(teacher.id, next)}
                    label={`Выбрать ${teacher.full_name}`}
                  />
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => onSelect(teacher.id, true)}
                  aria-label={`Выбрать ${teacher.full_name}`}
                  className="grid h-11 w-11 shrink-0 place-items-center rounded-full"
                >
                  <Avatar name={teacher.full_name} size={38} />
                </button>
              )}

              <button
                type="button"
                onClick={() => actions.onOpen(teacher)}
                className="flex min-h-[44px] min-w-0 flex-1 flex-col items-start justify-center gap-1 text-left"
              >
                <span className="flex w-full min-w-0 items-center gap-2">
                  <ColorMark color={teacher.color} />
                  <span className="min-w-0 flex-1 truncate text-[14.5px] font-medium tracking-[-.01em] text-heading">
                    {teacher.full_name}
                  </span>
                  <ChevronRight size={16} className="shrink-0 text-faint" strokeWidth={2} />
                </span>
                <span className="flex w-full min-w-0 flex-wrap items-center gap-1.5">
                  <Pill tone={status.tone}>{status.label}</Pill>
                  <span className="text-[12px] text-muted">{genderShort(teacher.gender)}</span>
                </span>
                <span className="w-full min-w-0 truncate text-[12px] text-muted">
                  {phone ? formatPhone(phone.value) : (teacher.contacts[0]?.value ?? "Нет контактов")}
                </span>
              </button>

              <RowMenu teacher={teacher} actions={actions} className="h-11 w-11" />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function TeachersSkeleton() {
  return (
    <>
      <div className="hidden overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel md:block">
        {Array.from({ length: 8 }, (_, index) => (
          <div key={index} className="flex h-[68px] items-center gap-3 border-b border-line px-4 last:border-b-0">
            <Skeleton className="h-[18px] w-[18px] rounded-[6px]" />
            <Skeleton className="h-[34px] w-[34px] rounded-full" />
            <Skeleton className="h-3.5 w-[22%]" />
            <Skeleton className="ml-auto h-3.5 w-[140px]" />
            <Skeleton className="h-3.5 w-[90px]" />
            <Skeleton className="h-[18px] w-[86px] rounded-full" />
          </div>
        ))}
      </div>
      <div className="flex flex-col gap-2 md:hidden">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="flex items-center gap-3 rounded-[14px] border border-line bg-panel p-3">
            <Skeleton className="h-[38px] w-[38px] rounded-full" />
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <Skeleton className="h-3.5 w-1/2" />
              <Skeleton className="h-3 w-2/3" />
            </div>
          </div>
        ))}
      </div>
    </>
  );
}
