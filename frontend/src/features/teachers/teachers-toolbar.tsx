"use client";

import {
  Archive,
  ArchiveRestore,
  Building2,
  Columns3,
  Download,
  FileSpreadsheet,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  UserRound,
} from "lucide-react";
import { Button, Checkbox } from "@/components/ui/controls";
import { Menu, Popover, type MenuItem } from "@/components/ui/overlay";
import { COLUMNS, type ColumnKey } from "./columns";
import { pluralTeachers } from "./model";

/* ==========================================================================
   The action bar.

   One line on desktop, in the order the brief asks for: Добавить · Править ·
   Отчёты · Другое … Фильтр. Below `lg` the middle three fold into a single ⋯,
   so the primary action and the filter stay reachable at every width.

   Nothing here is decorative: an entry either has an endpoint behind it or is
   disabled with the reason shown inline.
   ========================================================================== */

export type ToolbarProps = {
  selectedCount: number;
  /** True when every selected teacher is already archived — the pair of archive
   *  actions is then offered the other way round. */
  allArchived: boolean;
  busy: boolean;
  /** What the member may actually do. A control they would be refused is not
   *  rendered — the endpoint behind it checks the same permission. */
  canCreate: boolean;
  canUpdate: boolean;
  canDelete: boolean;
  onAdd: () => void;
  onEdit: () => void;
  onReport: () => void;
  onExport: () => void;
  onAssignBranch: () => void;
  onAssignManager: () => void;
  onArchive: (archived: boolean) => void;
  onDelete: () => void;
  onRefresh: () => void;
  columns: readonly ColumnKey[];
  onToggleColumn: (key: ColumnKey, next: boolean) => void;
  onResetColumns: () => void;
  filter: React.ReactNode;
};

export function TeachersToolbar(props: ToolbarProps) {
  const { selectedCount, busy } = props;
  const none = selectedCount === 0;
  const needsOne = selectedCount !== 1;
  const count = String(selectedCount);

  const reports: MenuItem[] = [
    {
      label: "Аналитика",
      icon: <FileSpreadsheet size={15} strokeWidth={1.8} />,
      onSelect: props.onReport,
    },
    {
      label: "Выгрузить CSV",
      icon: <Download size={15} strokeWidth={1.8} />,
      onSelect: props.onExport,
    },
  ];

  const other: Array<MenuItem | "separator"> = [
    {
      label: "Назначить филиал",
      icon: <Building2 size={15} strokeWidth={1.8} />,
      disabled: none || busy,
      hint: none ? "выберите" : count,
      onSelect: props.onAssignBranch,
    },
    {
      label: "Изменить ответственного",
      icon: <UserRound size={15} strokeWidth={1.8} />,
      disabled: none || busy,
      hint: none ? "выберите" : count,
      onSelect: props.onAssignManager,
    },
    ...(props.canUpdate ? [
    props.allArchived
      ? ({
          label: "Восстановить",
          icon: <ArchiveRestore size={15} strokeWidth={1.8} />,
          disabled: none || busy,
          hint: none ? "выберите" : count,
          onSelect: () => props.onArchive(false),
        } as MenuItem)
      : ({
          label: "Архивировать",
          icon: <Archive size={15} strokeWidth={1.8} />,
          disabled: none || busy,
          hint: none ? "выберите" : count,
          onSelect: () => props.onArchive(true),
        } as MenuItem),
    ] : []),
    ...(props.canDelete
      ? [
          {
            label: "Удалить",
            icon: <Trash2 size={15} strokeWidth={1.8} />,
            danger: true,
            disabled: none || busy,
            hint: none ? "выберите" : count,
            onSelect: props.onDelete,
          } as MenuItem,
        ]
      : []),
    "separator",
    { label: "Обновить список", icon: <RefreshCw size={15} strokeWidth={1.8} />, onSelect: props.onRefresh },
  ];

  const collapsed: Array<MenuItem | "separator"> = [
    {
      label: "Править",
      icon: <Pencil size={15} strokeWidth={1.8} />,
      disabled: needsOne,
      hint: none ? "выберите" : selectedCount > 1 ? "только один" : undefined,
      onSelect: props.onEdit,
    },
    "separator",
    ...reports,
    "separator",
    ...other,
  ];

  return (
    <div className="flex flex-wrap items-center gap-2">
      {props.canCreate && (
        <Button variant="primary" onClick={props.onAdd}>
          <Plus size={16} strokeWidth={2.2} />
          Добавить
        </Button>
      )}

      <div className="hidden items-center gap-2 lg:flex">
        {props.canUpdate && (
        <Button
          disabled={needsOne}
          onClick={props.onEdit}
          title={none ? "Выберите одного педагога" : selectedCount > 1 ? "Выберите только одного педагога" : undefined}
        >
          <Pencil size={14} strokeWidth={1.9} />
          Править
        </Button>
        )}

        <Menu
          label="Отчёты"
          items={reports}
          trigger={({ open, onClick, ref }) => (
            <Button ref={ref} onClick={onClick} aria-haspopup="menu" aria-expanded={open}>
              Отчёты
            </Button>
          )}
        />

        <Menu
          label="Другое"
          items={other}
          trigger={({ open, onClick, ref }) => (
            <Button ref={ref} onClick={onClick} aria-haspopup="menu" aria-expanded={open}>
              Другое
            </Button>
          )}
        />
      </div>

      <Menu
        label="Действия"
        items={collapsed}
        trigger={({ open, onClick, ref }) => (
          <Button
            ref={ref}
            onClick={onClick}
            aria-haspopup="menu"
            aria-expanded={open}
            aria-label="Ещё действия"
            className="lg:hidden"
          >
            <MoreHorizontal size={16} strokeWidth={1.9} />
          </Button>
        )}
      />

      {selectedCount > 0 && (
        <span className="text-[12.5px] text-muted" aria-live="polite">
          Выбрано: {pluralTeachers(selectedCount)}
        </span>
      )}

      <div className="ml-auto flex items-center gap-2">
        <ColumnPicker
          columns={props.columns}
          onToggle={props.onToggleColumn}
          onReset={props.onResetColumns}
        />
        {props.filter}
      </div>
    </div>
  );
}


/** «Настроить поля» — which columns the roster shows, remembered per browser.
 *  The list is AlfaCRM's own, so an operator moving across finds the same set. */
function ColumnPicker({
  columns,
  onToggle,
  onReset,
}: {
  columns: readonly ColumnKey[];
  onToggle: (key: ColumnKey, next: boolean) => void;
  onReset: () => void;
}) {
  return (
    <Popover
      align="end"
      dock
      label="Настроить поля"
      className="w-[min(92vw,280px)] sm:w-[280px]"
      trigger={({ open, onClick, ref }) => (
        <Button ref={ref} onClick={onClick} aria-haspopup="dialog" aria-expanded={open} aria-label="Настроить поля">
          <Columns3 size={15} strokeWidth={1.9} />
          <span className="hidden xl:inline">Поля</span>
        </Button>
      )}
    >
      {() => (
        <div className="flex flex-col">
          <p className="px-3.5 pb-1 pt-3 text-[11.5px] text-faint">Столбец «ФИО» показывается всегда.</p>
          <ul className="max-h-[min(60vh,360px)] overflow-y-auto overscroll-contain px-1.5 pb-1.5">
            {COLUMNS.map((column) => (
              <li key={column.key}>
                <label className="flex cursor-pointer items-center gap-2.5 rounded-[9px] px-2 py-[7px] text-[13px] text-fg transition-colors hover:bg-selected">
                  <Checkbox
                    checked={columns.includes(column.key)}
                    onChange={(next) => onToggle(column.key, next)}
                    label={column.label}
                  />
                  {column.label}
                </label>
              </li>
            ))}
          </ul>
          <div className="ap-safe-b border-t border-line px-3.5 py-2.5">
            <button type="button" onClick={onReset} className="text-[12.5px] text-solid transition-colors hover:underline">
              Вернуть по умолчанию
            </button>
          </div>
        </div>
      )}
    </Popover>
  );
}
