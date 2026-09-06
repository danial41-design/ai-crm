"use client";

import { DndContext, type DragEndEvent, useDraggable, useDroppable } from "@dnd-kit/core";
import { GripVertical } from "lucide-react";
import { Avatar, Pill } from "@/components/ui/controls";
import { ChannelChips } from "@/components/ui/channel-chips";
import { formatRelative, type ClientRow } from "./model";
import type { Stage } from "@/lib/contracts";

/**
 * The funnel: the same client records as the list, arranged by stage.
 *
 * Dragging only asks. The card moves after the backend — or the operator, via
 * the confirmation modal — says so, which is why `onMove` is a request and this
 * component never mutates anything itself.
 */
export function ClientsBoard({
  rows,
  stages,
  busy,
  onOpen,
  onMove,
}: {
  rows: readonly ClientRow[];
  stages: readonly Stage[];
  busy: boolean;
  onOpen: (row: ClientRow) => void;
  onMove: (leadId: string, stageId: string, version: number) => void;
}) {
  function handleDragEnd(event: DragEndEvent) {
    const target = stages.find((stage) => stage.id === event.over?.id);
    const row = rows.find((item) => item.id === event.active.id);
    if (!target || !row || row.lead.stage_id === target.id) return;
    onMove(row.id, target.id, row.lead.version);
  }

  return (
    <DndContext onDragEnd={handleDragEnd}>
      <div className="-mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-3 md:mx-0 md:px-0">
        {stages.map((stage) => (
          <Column
            key={stage.id}
            stage={stage}
            rows={rows.filter((row) => row.lead.stage_id === stage.id)}
            busy={busy}
            onOpen={onOpen}
          />
        ))}
      </div>
    </DndContext>
  );
}

function Column({
  stage,
  rows,
  busy,
  onOpen,
}: {
  stage: Stage;
  rows: readonly ClientRow[];
  busy: boolean;
  onOpen: (row: ClientRow) => void;
}) {
  const { isOver, setNodeRef } = useDroppable({ id: stage.id, disabled: busy });
  return (
    <section className="w-[272px] shrink-0 snap-start">
      <div className="flex items-center justify-between gap-2 px-1 pb-2">
        <b className="truncate text-[13px] font-semibold tracking-[-.01em] text-heading">{stage.name}</b>
        <span className="shrink-0 rounded-full bg-panel-subtle px-2 text-[11.5px] leading-[19px] text-muted">
          {rows.length}
        </span>
      </div>
      <div
        ref={setNodeRef}
        className={`min-h-[180px] space-y-2 rounded-[16px] border p-2 transition-colors
                    ${isOver ? "border-info-border bg-info-soft" : "border-line bg-panel-subtle"}`}
      >
        {rows.map((row) => (
          <Card key={row.id} row={row} busy={busy} onOpen={() => onOpen(row)} />
        ))}
        {rows.length === 0 && (
          <p className="px-2 py-6 text-center text-[12px] text-faint">Пусто</p>
        )}
      </div>
    </section>
  );
}

function Card({ row, busy, onOpen }: { row: ClientRow; busy: boolean; onOpen: () => void }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({ id: row.id, disabled: busy });

  return (
    <article
      ref={setNodeRef}
      style={{ transform: transform ? `translate3d(${transform.x}px, ${transform.y}px, 0)` : undefined }}
      className={`rounded-[12px] border border-line bg-panel p-2.5 shadow-panel transition-shadow
                  ${isDragging ? "z-30 opacity-80 shadow-raised" : "hover:shadow-pop"}`}
    >
      <div className="flex items-start gap-2">
        <Avatar name={row.name} size={28} />
        <button type="button" onClick={onOpen} className="min-w-0 flex-1 text-left">
          <b className="block truncate text-[13px] font-medium tracking-[-.01em] text-heading">{row.name}</b>
          <span className="mt-0.5 block truncate text-[11.5px] text-muted">
            {row.source || row.phone || "Без источника"}
          </span>
        </button>
        <button
          aria-label={`Переместить ${row.name}`}
          onClick={(event) => event.stopPropagation()}
          className="-mr-1 shrink-0 cursor-grab touch-none rounded-[7px] p-1 text-faint hover:bg-panel-hover hover:text-fg"
          {...listeners}
          {...attributes}
        >
          <GripVertical size={14} strokeWidth={1.9} />
        </button>
      </div>

      <ChannelChips contact={row.contact} className="mt-2" />

      <div className="mt-2 flex items-center justify-between gap-2">
        {row.flag ? <Pill tone={row.flag.tone}>{row.flag.label}</Pill> : <span />}
        <span className="shrink-0 text-[11px] text-muted" title={row.nextContactAt ?? undefined}>
          {row.nextContactAt ? formatRelative(row.nextContactAt) : "без плана"}
        </span>
      </div>
    </article>
  );
}
