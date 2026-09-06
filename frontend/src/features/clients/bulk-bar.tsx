"use client";

import { Bot, BotOff, Send, Trash2, UserRound, Workflow, X } from "lucide-react";
import { Button } from "@/components/ui/controls";
import { Menu } from "@/components/ui/overlay";
import type { Member, Stage } from "@/lib/contracts";

/**
 * The contextual toolbar. It floats over the list rather than pushing it down,
 * so the rows a manager just picked stay exactly where they were.
 *
 * Only actions with an endpoint behind them appear here. Archiving is
 * deliberately absent: in this backend an archive is something the autopilot
 * concludes after a lead stops replying, not a button an operator presses, and
 * a control that silently did nothing would be worse than its absence.
 */
export function BulkBar({
  count,
  stages,
  owners,
  canReadMembers,
  anyActive,
  onClear,
  onAssign,
  onMove,
  onToggleAI,
  onBroadcast,
  onDelete,
  busy,
}: {
  count: number;
  stages: readonly Stage[];
  owners: readonly Member[];
  canReadMembers: boolean;
  /** True when at least one selected card still has AI running. */
  anyActive: boolean;
  onClear: () => void;
  onAssign: (membershipId: string | null) => void;
  onMove: (stageId: string) => void;
  onToggleAI: (paused: boolean) => void;
  onBroadcast: () => void;
  onDelete: () => void;
  busy: boolean;
}) {
  const plural = count % 10 === 1 && count % 100 !== 11 ? "клиент" : count % 10 >= 2 && count % 10 <= 4 && (count % 100 < 10 || count % 100 >= 20) ? "клиента" : "клиентов";

  return (
    <div
      role="region"
      aria-label="Действия над выбранными клиентами"
      className="ap-rise pointer-events-none fixed inset-x-0 bottom-0 z-[60] flex justify-center px-3 pb-3 ap-safe-b"
    >
      <div className="ap-blur pointer-events-auto flex max-w-full items-center gap-1.5 overflow-x-auto rounded-[14px] border border-line px-2 py-2 shadow-raised">
        <span className="shrink-0 whitespace-nowrap px-2 text-[13px] font-medium text-heading">
          {count} {plural}
        </span>
        <span aria-hidden="true" className="mx-0.5 h-5 w-px shrink-0 bg-line" />

        {canReadMembers && (
          <Menu
            label="Назначить ответственного"
            items={[
              { label: "Снять ответственного", icon: <UserRound size={15} strokeWidth={1.8} />, onSelect: () => onAssign(null) },
              "separator",
              ...owners.map((member) => ({
                label: member.full_name || member.email,
                onSelect: () => onAssign(member.membership_id),
              })),
            ]}
            trigger={({ open, onClick, ref }) => (
              <Button ref={ref} size="sm" onClick={onClick} disabled={busy} aria-expanded={open} aria-haspopup="menu">
                <UserRound size={14} strokeWidth={1.9} />
                Ответственный
              </Button>
            )}
          />
        )}

        <Menu
          label="Перевести на этап"
          items={stages.map((stage) => ({ label: stage.name, onSelect: () => onMove(stage.id) }))}
          trigger={({ open, onClick, ref }) => (
            <Button ref={ref} size="sm" onClick={onClick} disabled={busy} aria-expanded={open} aria-haspopup="menu">
              <Workflow size={14} strokeWidth={1.9} />
              Этап
            </Button>
          )}
        />

        <Button size="sm" disabled={busy} onClick={() => onToggleAI(anyActive)}>
          {anyActive ? <BotOff size={14} strokeWidth={1.9} /> : <Bot size={14} strokeWidth={1.9} />}
          {anyActive ? "Остановить AI" : "Включить AI"}
        </Button>

        <Button size="sm" disabled={busy} onClick={onBroadcast}>
          <Send size={14} strokeWidth={1.9} />
          Рассылка
        </Button>

        <Button size="sm" variant="danger" disabled={busy} onClick={onDelete}>
          <Trash2 size={14} strokeWidth={1.9} />
          Удалить
        </Button>

        <span aria-hidden="true" className="mx-0.5 h-5 w-px shrink-0 bg-line" />
        <button
          type="button"
          onClick={onClear}
          aria-label="Снять выделение"
          className="grid h-8 w-8 shrink-0 place-items-center rounded-[8px] text-muted transition-colors hover:bg-panel-hover hover:text-fg"
        >
          <X size={16} strokeWidth={2} />
        </button>
      </div>
    </div>
  );
}
