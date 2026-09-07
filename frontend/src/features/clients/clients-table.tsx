"use client";

import {
  Bot,
  BotOff,
  ChevronRight,
  ChevronsUpDown,
  ChevronDown,
  ChevronUp,
  Copy,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Phone,
  Trash2,
  UserRound,
} from "lucide-react";
import { Avatar, Checkbox, Pill, Skeleton } from "@/components/ui/controls";
import { Menu, type MenuItem } from "@/components/ui/overlay";
import { shortName } from "@/components/layout/session";
import { COLUMNS, type ColumnKey } from "./columns";
import {
  ageFrom,
  formatAge,
  formatBirthDate,
  formatDay,
  formatMoney,
  formatPhone,
  formatRelative,
  nextSort,
  type ClientRow,
  type Sort,
  type SortKey,
} from "./model";

/* ==========================================================================
   The client list.

   Two renderings of the same rows: a table on desktop, cards on phones. Not a
   shrunken table — below `md` the columns that only make sense side by side
   move into the card's second line, and every target is at least 44px.

   Which columns appear is the user's choice (see `columns.ts`); the table
   scrolls horizontally inside its own frame when they turn on more than fit,
   so the page itself never scrolls sideways.
   ========================================================================== */

export type RowActions = {
  onOpen: (row: ClientRow) => void;
  onEdit: (row: ClientRow) => void;
  onMessage: (row: ClientRow) => void;
  onToggleAI: (row: ClientRow) => void;
  onDelete: (row: ClientRow) => void;
};

function actionsFor(row: ClientRow, actions: RowActions): Array<MenuItem | "separator"> {
  return [
    { label: "Открыть карточку", icon: <UserRound size={15} strokeWidth={1.8} />, onSelect: () => actions.onOpen(row) },
    { label: "Править", icon: <Pencil size={15} strokeWidth={1.8} />, onSelect: () => actions.onEdit(row) },
    {
      label: "Написать",
      icon: <MessageSquare size={15} strokeWidth={1.8} />,
      disabled: !row.contact,
      hint: row.contact ? undefined : "нет контакта",
      onSelect: () => actions.onMessage(row),
    },
    {
      label: "Позвонить",
      icon: <Phone size={15} strokeWidth={1.8} />,
      disabled: !row.phone,
      hint: row.phone ? undefined : "нет номера",
      onSelect: () => {
        window.location.href = `tel:${row.phone.replace(/[^\d+]/g, "")}`;
      },
    },
    {
      label: "Скопировать телефон",
      icon: <Copy size={15} strokeWidth={1.8} />,
      disabled: !row.phone,
      onSelect: () => void navigator.clipboard?.writeText(row.phone),
    },
    {
      label: row.lead.ai_paused ? "Включить AI" : "Остановить AI",
      icon: row.lead.ai_paused ? <Bot size={15} strokeWidth={1.8} /> : <BotOff size={15} strokeWidth={1.8} />,
      onSelect: () => actions.onToggleAI(row),
    },
    "separator",
    {
      label: "Удалить",
      icon: <Trash2 size={15} strokeWidth={1.8} />,
      danger: true,
      onSelect: () => actions.onDelete(row),
    },
  ];
}

function RowMenu({ row, actions, className = "" }: { row: ClientRow; actions: RowActions; className?: string }) {
  return (
    <Menu
      align="end"
      label={`Действия: ${row.name}`}
      items={actionsFor(row, actions)}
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
          aria-label={`Действия: ${row.name}`}
          className={`grid h-8 w-8 place-items-center rounded-[8px] text-muted transition-colors hover:bg-panel-hover hover:text-fg ${open ? "bg-panel-hover text-fg" : ""} ${className}`}
        >
          <MoreHorizontal size={17} strokeWidth={1.9} />
        </button>
      )}
    />
  );
}

function Contacts({ row }: { row: ClientRow }) {
  if (!row.phone && !row.email) {
    return <span className="text-[12.5px] text-faint">Нет контактов</span>;
  }
  return (
    <span className="flex min-w-0 flex-col leading-tight">
      {row.phone && (
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-[13px] text-fg">{formatPhone(row.phone)}</span>
          {row.whatsapp && (
            <span
              title="Есть WhatsApp"
              aria-label="Есть WhatsApp"
              className="shrink-0 rounded-[5px] bg-accent-soft px-1 text-[9.5px] font-semibold uppercase leading-[14px] text-accent"
            >
              wa
            </span>
          )}
        </span>
      )}
      {row.email && <span className="truncate text-[12px] text-muted">{row.email}</span>}
    </span>
  );
}

/** The body of one data column, keyed off the column definition. */
function Cell({ column, row }: { column: ColumnKey; row: ClientRow }) {
  switch (column) {
    case "status":
      return (
        <span className="flex min-w-0 flex-col items-start gap-1">
          <Pill tone={row.status.tone}>{row.status.label}</Pill>
          {row.flag && <Pill tone={row.flag.tone}>{row.flag.label}</Pill>}
        </span>
      );
    case "contacts":
      return <Contacts row={row} />;
    case "amount":
      return (
        <span className={`block text-right text-[13px] tabular-nums ${row.amount === null ? "text-faint" : "text-fg"}`}>
          {formatMoney(row.amount, row.currency)}
        </span>
      );
    case "owner":
      return (
        <span className="truncate text-[13px] text-fg">
          {row.owner ? shortName(row.owner) : <span className="text-faint">Не назначен</span>}
        </span>
      );
    case "company":
      return (
        <span className="truncate text-[13px] text-fg">
          {row.company?.name ?? <span className="text-faint">Физ. лицо</span>}
        </span>
      );
    case "source":
      return <span className="truncate text-[13px] text-muted">{row.source || "—"}</span>;
    case "birth": {
      const age = ageFrom(row.birthDate);
      return (
        <span className="flex min-w-0 flex-col leading-tight">
          <span className="truncate text-[13px] text-fg">{formatBirthDate(row.birthDate)}</span>
          {age !== null && <span className="text-[11.5px] text-faint">{formatAge(age)}</span>}
        </span>
      );
    }
    case "created":
      return <span className="text-[13px] text-muted">{formatDay(row.createdAt)}</span>;
    case "last":
      return (
        <span className="text-[13px] text-muted" title={row.lastContactAt ?? undefined}>
          {formatRelative(row.lastContactAt)}
        </span>
      );
    default:
      return (
        <span
          className={`text-[13px] ${row.overdue ? "font-medium text-warn" : "text-muted"}`}
          title={row.nextContactAt ?? undefined}
        >
          {row.nextContactAt ? formatRelative(row.nextContactAt) : <span className="text-faint">Не назначено</span>}
        </span>
      );
  }
}

const HEAD = "whitespace-nowrap px-3 py-2 text-left text-[12px] font-medium text-faint";

/** A header that sorts. Cycles ascending → descending → unsorted on each click. */
function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
  align,
}: {
  label: string;
  sortKey: SortKey;
  sort: Sort;
  onSort: (next: Sort) => void;
  align?: "right";
}) {
  const active = sort?.key === sortKey ? sort.dir : null;
  const Icon = active === "asc" ? ChevronUp : active === "desc" ? ChevronDown : ChevronsUpDown;
  return (
    <button
      type="button"
      onClick={() => onSort(nextSort(sort, sortKey))}
      aria-label={`Сортировать по «${label}»`}
      className={`-mx-1 inline-flex max-w-full items-center gap-1 rounded-[6px] px-1 py-0.5 transition-colors
                  hover:text-fg ${active ? "text-fg" : ""} ${align === "right" ? "ml-auto flex-row-reverse" : ""}`}
    >
      <span className="truncate">{label}</span>
      <Icon size={13} strokeWidth={2} className={`shrink-0 ${active ? "opacity-100" : "opacity-45"}`} />
    </button>
  );
}

export function ClientTable({
  rows,
  columns,
  selected,
  sort,
  onSort,
  onSelect,
  onSelectAll,
  actions,
}: {
  rows: readonly ClientRow[];
  /** Visible data columns, in `COLUMNS` order. */
  columns: readonly ColumnKey[];
  selected: ReadonlySet<string>;
  sort: Sort;
  onSort: (next: Sort) => void;
  onSelect: (id: string, next: boolean) => void;
  onSelectAll: (next: boolean) => void;
  actions: RowActions;
}) {
  const shown = COLUMNS.filter((column) => columns.includes(column.key));
  const allSelected = rows.length > 0 && rows.every((row) => selected.has(row.id));
  const someSelected = !allSelected && rows.some((row) => selected.has(row.id));
  // The name column absorbs the slack, but never shrinks below a readable width;
  // past that the frame scrolls rather than truncating every client to an ellipsis.
  const minWidth = 46 + 232 + 52 + shown.reduce((total, column) => total + column.width, 0);

  return (
    // `contain: paint` is load-bearing, not decoration. Without it the table's
    // width escapes the scrolling frame and becomes scrollable overflow on the
    // document itself, dragging the sidebar and header sideways with it —
    // `overflow: hidden` alone does not stop that for a table box. Popovers are
    // portalled to the body, so nothing that needs to escape lives in here.
    <div className="hidden overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel [contain:paint] md:block">
      <div className="overflow-x-auto overscroll-x-contain">
        <table className="w-full table-fixed border-collapse" style={{ minWidth }}>
          <caption className="sr-only">Клиенты</caption>
          <colgroup>
            <col style={{ width: 46 }} />
            <col />
            {shown.map((column) => (
              <col key={column.key} style={{ width: column.width }} />
            ))}
            <col style={{ width: 52 }} />
          </colgroup>
          <thead>
            <tr className="border-b border-line bg-panel-subtle">
              <th scope="col" className="px-3 py-2">
                <Checkbox
                  checked={allSelected}
                  indeterminate={someSelected}
                  onChange={onSelectAll}
                  label="Выбрать всех на странице"
                />
              </th>
              <th scope="col" className={HEAD}>
                <SortHeader label="Клиент" sortKey="name" sort={sort} onSort={onSort} />
              </th>
              {shown.map((column) => (
                <th key={column.key} scope="col" className={`${HEAD} ${column.align === "right" ? "text-right" : ""}`}>
                  {column.sort ? (
                    <SortHeader
                      label={column.label}
                      sortKey={column.sort}
                      sort={sort}
                      onSort={onSort}
                      align={column.align}
                    />
                  ) : (
                    column.label
                  )}
                </th>
              ))}
              <th scope="col" className="px-2 py-2">
                <span className="sr-only">Действия</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const picked = selected.has(row.id);
              return (
                <tr
                  key={row.id}
                  onClick={() => actions.onOpen(row)}
                  className={`h-[68px] cursor-pointer border-b border-line transition-colors last:border-b-0
                              ${picked ? "bg-info-soft" : "hover:bg-panel-subtle"}`}
                >
                  <td className="px-3" onClick={(event) => event.stopPropagation()}>
                    <Checkbox
                      checked={picked}
                      onChange={(next) => onSelect(row.id, next)}
                      label={`Выбрать ${row.name}`}
                    />
                  </td>
                  <td className="px-3">
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Avatar name={row.name} size={34} />
                      <span className="flex min-w-0 flex-col leading-tight">
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            actions.onOpen(row);
                          }}
                          className="truncate text-left text-[13.5px] font-medium tracking-[-.01em] text-heading hover:underline"
                        >
                          {row.name}
                        </button>
                        <span className="truncate text-[12px] text-muted">
                          {row.company?.name || row.source || row.lead.notes || `Создан ${formatDay(row.createdAt)}`}
                        </span>
                      </span>
                    </span>
                  </td>
                  {shown.map((column) => (
                    <td key={column.key} className="px-3">
                      <Cell column={column.key} row={row} />
                    </td>
                  ))}
                  <td className="px-2" onClick={(event) => event.stopPropagation()}>
                    <RowMenu row={row} actions={actions} />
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

export function ClientCards({
  rows,
  selected,
  onSelect,
  actions,
  selecting,
}: {
  rows: readonly ClientRow[];
  selected: ReadonlySet<string>;
  onSelect: (id: string, next: boolean) => void;
  actions: RowActions;
  /** Checkboxes appear only once a selection has started, so a one-handed tap
   *  opens the card instead of picking it. */
  selecting: boolean;
}) {
  return (
    <ul className="flex flex-col gap-2 md:hidden">
      {rows.map((row) => {
        const picked = selected.has(row.id);
        return (
          <li key={row.id}>
            <div
              className={`flex items-center gap-3 rounded-[14px] border bg-panel p-3 shadow-panel transition-colors
                          ${picked ? "border-info-border bg-info-soft" : "border-line"}`}
            >
              {selecting ? (
                <span className="grid h-11 w-11 shrink-0 place-items-center">
                  <Checkbox checked={picked} onChange={(next) => onSelect(row.id, next)} label={`Выбрать ${row.name}`} />
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => onSelect(row.id, true)}
                  aria-label={`Выбрать ${row.name}`}
                  className="grid h-11 w-11 shrink-0 place-items-center rounded-full"
                >
                  <Avatar name={row.name} size={38} />
                </button>
              )}

              <button
                type="button"
                onClick={() => actions.onOpen(row)}
                className="flex min-h-[44px] min-w-0 flex-1 flex-col items-start justify-center gap-1 text-left"
              >
                <span className="flex w-full min-w-0 items-center gap-2">
                  <span className="min-w-0 flex-1 truncate text-[14.5px] font-medium tracking-[-.01em] text-heading">
                    {row.name}
                  </span>
                  <ChevronRight size={16} className="shrink-0 text-faint" strokeWidth={2} />
                </span>
                <span className="flex w-full min-w-0 flex-wrap items-center gap-1.5">
                  <Pill tone={row.status.tone}>{row.status.label}</Pill>
                  {row.flag && <Pill tone={row.flag.tone}>{row.flag.label}</Pill>}
                </span>
                <span className="flex w-full min-w-0 items-center gap-2 text-[12px] text-muted">
                  <span className="min-w-0 flex-1 truncate">
                    {row.phone ? formatPhone(row.phone) : row.email || "Нет контактов"}
                  </span>
                  {row.nextContactAt && <span className="shrink-0">{formatRelative(row.nextContactAt)}</span>}
                </span>
              </button>

              <RowMenu row={row} actions={actions} className="h-11 w-11" />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** Skeleton rows sized to the real ones so nothing jumps when data lands. */
export function ClientListSkeleton() {
  return (
    <>
      <div className="hidden overflow-hidden rounded-[16px] border border-line bg-panel shadow-panel md:block">
        {Array.from({ length: 8 }, (_, index) => (
          <div key={index} className="flex h-[68px] items-center gap-3 border-b border-line px-4 last:border-b-0">
            <Skeleton className="h-[18px] w-[18px] rounded-[6px]" />
            <Skeleton className="h-[34px] w-[34px] rounded-full" />
            <Skeleton className="h-3.5 w-[22%]" />
            <Skeleton className="ml-auto h-[18px] w-[110px] rounded-full" />
            <Skeleton className="h-3.5 w-[130px]" />
            <Skeleton className="h-3.5 w-[90px]" />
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
