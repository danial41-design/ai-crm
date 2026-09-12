"use client";

import {
  Bot,
  BotOff,
  CircleAlert,
  Columns3,
  Download,
  FileSpreadsheet,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Trash2,
  UserRound,
  Workflow,
} from "lucide-react";
import { Button, Checkbox } from "@/components/ui/controls";
import { Menu, Popover, type MenuItem } from "@/components/ui/overlay";
import { COLUMNS, type ColumnKey } from "./columns";

/* ==========================================================================
   The action bar.

   One line on desktop, in the order the old CRM trained people to expect:
   Добавить · Править · Рассылка · Отчёты · Другое … Фильтр. Below `lg` the four
   middle actions fold into a single ⋯ button rather than wrapping onto a second
   row — the primary action and the filter stay reachable at every width.

   Nothing here is decorative: every entry either has an endpoint behind it or
   is disabled with the reason shown inline.
   ========================================================================== */

export type ToolbarProps = {
  selectedCount: number;
  visibleCount: number;
  /** True when at least one selected card still has AI running. */
  anyActive: boolean;
  busy: boolean;
  /** False until the organization has a funnel to put a client on. The primary
   *  button then offers to build one instead of pretending it can add a client —
   *  a lead needs a pipeline and a stage, so there is nowhere to put one yet. */
  canAdd: boolean;
  /** What the member may actually do. A control they would be refused is not
   *  rendered — the endpoint behind it checks the same permission, so this is
   *  tidiness rather than the control. */
  canCreate: boolean;
  canUpdate: boolean;
  canDelete: boolean;
  canSend: boolean;
  columns: readonly ColumnKey[];
  onToggleColumn: (key: ColumnKey, next: boolean) => void;
  onResetColumns: () => void;
  onAdd: () => void;
  onEdit: () => void;
  onBroadcast: () => void;
  onAnalytics: () => void;
  onExport: () => void;
  onAssign: () => void;
  onStage: () => void;
  onToggleAI: () => void;
  onDelete: () => void;
  onConfigureFunnel: () => void;
  onAskAI: () => void;
  onRefresh: () => void;
  stuckCount: number;
  showingStuck: boolean;
  onShowStuck: () => void;
  /** «Фильтр», passed in so the toolbar does not own filter state. */
  filter: React.ReactNode;
};

export function ClientsToolbar(props: ToolbarProps) {
  const { selectedCount, busy } = props;
  const none = selectedCount === 0;
  const needsOne = selectedCount !== 1;

  const reports: MenuItem[] = [
    {
      label: "Аналитика воронки",
      icon: <FileSpreadsheet size={15} strokeWidth={1.8} />,
      onSelect: props.onAnalytics,
    },
    {
      label: `Выгрузить CSV (${props.visibleCount})`,
      icon: <Download size={15} strokeWidth={1.8} />,
      disabled: props.visibleCount === 0,
      onSelect: props.onExport,
    },
  ];

  // Selection-scoped entries come first and say why they are unavailable, so the
  // menu explains the state of the list instead of just greying out.
  const other: Array<MenuItem | "separator"> = [
    {
      label: "Изменить ответственного",
      icon: <UserRound size={15} strokeWidth={1.8} />,
      disabled: none || busy,
      hint: none ? "выберите" : String(selectedCount),
      onSelect: props.onAssign,
    },
    {
      label: "Изменить этап",
      icon: <Workflow size={15} strokeWidth={1.8} />,
      disabled: none || busy,
      hint: none ? "выберите" : String(selectedCount),
      onSelect: props.onStage,
    },
    {
      label: props.anyActive ? "Остановить AI" : "Включить AI",
      icon: props.anyActive ? <BotOff size={15} strokeWidth={1.8} /> : <Bot size={15} strokeWidth={1.8} />,
      disabled: none || busy,
      hint: none ? "выберите" : undefined,
      onSelect: props.onToggleAI,
    },
    ...(props.canDelete
      ? [
          {
            label: "Удалить выбранных",
            icon: <Trash2 size={15} strokeWidth={1.8} />,
            danger: true,
            disabled: none || busy,
            hint: none ? "выберите" : String(selectedCount),
            onSelect: props.onDelete,
          } as MenuItem,
        ]
      : []),
    "separator",
    { label: "Настроить воронку", icon: <Workflow size={15} strokeWidth={1.8} />, onSelect: props.onConfigureFunnel },
    { label: "Импорт и настройка через ИИ", icon: <Sparkles size={15} strokeWidth={1.8} />, onSelect: props.onAskAI },
    { label: "Обновить список", icon: <RefreshCw size={15} strokeWidth={1.8} />, onSelect: props.onRefresh },
  ];

  /** Everything except «Добавить» and «Фильтр», for the narrow layout. */
  const collapsed: Array<MenuItem | "separator"> = [
    {
      label: "Править",
      icon: <Pencil size={15} strokeWidth={1.8} />,
      disabled: needsOne,
      hint: none ? "выберите" : selectedCount > 1 ? "только один" : undefined,
      onSelect: props.onEdit,
    },
    {
      label: "Рассылка",
      icon: <Send size={15} strokeWidth={1.8} />,
      disabled: none,
      hint: none ? "выберите" : String(selectedCount),
      onSelect: props.onBroadcast,
    },
    "separator",
    ...reports,
    "separator",
    ...other,
  ];

  return (
    <div className="flex flex-wrap items-center gap-2">
      {/* Never disabled. It used to be greyed out with no funnel, which made its
          own fallback unreachable: a disabled button fires no click, so the one
          control a new organization reaches for did nothing and explained nothing. */}
      {props.canCreate && (
        <Button variant="primary" onClick={props.onAdd}>
          {props.canAdd ? <Plus size={16} strokeWidth={2.2} /> : <Workflow size={16} strokeWidth={2} />}
          {props.canAdd ? "Добавить" : "Настроить воронку"}
        </Button>
      )}

      <div className="hidden items-center gap-2 lg:flex">
        {props.canUpdate && (
          <Button
            disabled={needsOne}
            onClick={props.onEdit}
            title={none ? "Выберите одного клиента" : selectedCount > 1 ? "Выберите только одного клиента" : undefined}
          >
            <Pencil size={14} strokeWidth={1.9} />
            Править
          </Button>
        )}

        {props.canSend && (
          <Button disabled={none} onClick={props.onBroadcast} title={none ? "Выберите клиентов" : undefined}>
            <Send size={14} strokeWidth={1.9} />
            Рассылка
            {selectedCount > 0 && <span className="text-faint">{selectedCount}</span>}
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

        <Button
          variant={props.showingStuck ? "primary" : "secondary"}
          onClick={props.onShowStuck}
          title="Касания, которые должны были начаться более 10 минут назад"
        >
          <CircleAlert size={15} strokeWidth={1.9} />
          Застрявшие лиды
          {props.stuckCount > 0 && <span className="text-current/75">{props.stuckCount}</span>}
        </Button>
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

/** «Настроить поля» — which columns the table shows, remembered per browser. */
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
          <p className="px-3.5 pb-1 pt-3 text-[11.5px] text-faint">
            Столбец «Клиент» показывается всегда.
          </p>
          <ul className="max-h-[min(60vh,340px)] overflow-y-auto overscroll-contain px-1.5 pb-1.5">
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
