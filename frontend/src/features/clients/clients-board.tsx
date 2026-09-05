"use client";

import { DndContext, type DragEndEvent, useDraggable, useDroppable } from "@dnd-kit/core";
import { GripVertical, Loader2, MessageSquare, Pencil, Plus, Search, Workflow } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { PendingActionModal } from "@/components/pending-action-modal";
import { EmptyState } from "@/components/ui/empty-state";
import { ChannelChips } from "@/components/ui/channel-chips";
import { Panel } from "@/components/ui/panel";
import { TabButton } from "@/components/ui/tab-button";
import { CustomSelect } from "@/components/ui/custom-select";
import { api } from "@/lib/api";
import { AddClientDialog } from "./add-client-dialog";
import { ClientDrawer } from "./client-drawer";
import type { Contact, Lead, PendingAction, Pipeline, Stage, ToolResult } from "@/lib/contracts";

/**
 * "4 ч", "2 д" — how long the card has sat without any change. Empty for the first
 * hour: a card touched minutes ago is not news, and "0 м" on every fresh card is
 * noise that hides the ones that really have gone quiet.
 */
function age(updatedAt: string): string {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(updatedAt).getTime()) / 60000));
  if (minutes < 60) return "";
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} ч`;
  return `${Math.round(hours / 24)} д`;
}

/** Inline counters: the same three numbers as before, without three panels of height. */
function StatBar({ leads, stages }: { leads: Lead[]; stages: Stage[] }) {
  const firstStageId = stages[0]?.id;
  const inProgress = new Set(
    stages
      .filter((stage) => stage.type === "OPEN" && stage.id !== firstStageId)
      .map((stage) => stage.id),
  );
  const metrics: ReadonlyArray<readonly [string, number]> = [
    ["Всего", leads.length],
    ["Новые", leads.filter((lead) => lead.stage_id === firstStageId).length],
    ["В работе", leads.filter((lead) => inProgress.has(lead.stage_id)).length],
  ];

  return (
    <div className="flex shrink-0 items-center gap-1 rounded-[10px] border border-line bg-panel px-1 py-1">
      {metrics.map(([label, value]) => (
        <span key={label} className="flex items-baseline gap-1.5 rounded-lg px-2 py-0.5">
          <span className="text-[11px] text-muted">{label}</span>
          <b className="text-[14px] font-extrabold leading-none text-heading">{value}</b>
        </span>
      ))}
    </div>
  );
}

function LeadCard({
  lead,
  contact,
  disabled,
  onOpen,
  onMessages,
}: {
  lead: Lead;
  contact: Contact | undefined;
  disabled: boolean;
  onOpen: () => void;
  onMessages: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: lead.id,
    disabled,
  });
  const stale = age(lead.updated_at);
  const action =
    "inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-line px-2 py-1 text-[11px] font-semibold text-muted transition-colors hover:bg-hovered hover:text-fg";

  return (
    <article
      ref={setNodeRef}
      style={{
        transform: transform ? `translate3d(${transform.x}px, ${transform.y}px, 0)` : undefined,
      }}
      className={`group rounded-xl border border-line bg-panel p-3 shadow-panel ${
        isDragging ? "z-30 opacity-70 shadow-raised" : ""
      }`}
    >
      <div className="flex items-start gap-1.5">
        <button
          type="button"
          onClick={onOpen}
          aria-label={`Открыть ${lead.title}`}
          className="min-w-0 flex-1 text-left"
        >
          <b className="block truncate text-[13px] font-semibold text-heading">{lead.title}</b>
        </button>
        {stale && (
          <span
            title={`Без изменений ${stale}`}
            className="shrink-0 rounded-full bg-subtle px-1.5 py-0.5 text-[10px] leading-4 text-muted"
          >
            {stale}
          </span>
        )}
        <button
          disabled={disabled}
          aria-label={`Переместить ${lead.title}`}
          onClick={(event) => event.stopPropagation()}
          className="-mr-1 -mt-0.5 shrink-0 cursor-grab touch-none rounded-lg p-1 text-muted hover:bg-hovered hover:text-fg"
          {...listeners}
          {...attributes}
        >
          <GripVertical size={15} />
        </button>
      </div>

      <ChannelChips contact={contact} className="mt-2" />

      <div className="mt-2 flex items-center justify-between gap-2">
        <span
          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
            lead.ai_paused
              ? "border-warn-border bg-warn-soft text-warn"
              : "border-accent-border bg-accent-soft text-accent"
          }`}
        >
          {lead.ai_paused ? "AI на паузе" : "AI активен"}
        </span>
        <span
          title={lead.notes || undefined}
          className={`min-w-0 flex-1 truncate text-right text-[11px] ${
            lead.notes ? "text-fg" : "text-muted"
          }`}
        >
          {lead.notes || "Без примечания"}
        </span>
      </div>
      {(lead.touch_reason || !lead.ai_paused) && (
        <p className="mt-2 truncate text-[10px] text-muted">
          {lead.touch_reason || (lead.next_touch_at ? `${lead.first_touch_pending ? "Первое касание" : "Ждём ответа до"}: ${new Date(lead.next_touch_at).toLocaleString("ru-RU")}` : "Следующее действие не назначено")}
        </p>
      )}

      {/* Revealed on hover where there is a pointer; always present on touch, which
          never fires hover and would otherwise leave these unreachable. */}
      <div className="mt-2 flex gap-1.5 md:hidden md:group-focus-within:flex md:group-hover:flex">
        <button type="button" onClick={onMessages} disabled={!contact} className={action}>
          <MessageSquare size={13} />
          Переписка
        </button>
        <button type="button" onClick={onOpen} className={action}>
          <Pencil size={13} />
          Изменить
        </button>
      </div>
    </article>
  );
}

function StageColumn({
  stage,
  leads,
  contacts,
  busy,
  onOpenLead,
  onMessages,
}: {
  stage: Stage;
  leads: Lead[];
  contacts: Map<string, Contact>;
  busy: boolean;
  onOpenLead: (leadId: string) => void;
  onMessages: (contactId: string) => void;
}) {
  const { isOver, setNodeRef } = useDroppable({ id: stage.id, disabled: busy });
  return (
    <section className="w-[280px] shrink-0">
      <div className="flex items-center justify-between px-1 pb-2.5">
        <b className="truncate text-[13px] font-semibold text-heading">{stage.name}</b>
        <span className="rounded-full bg-subtle px-2 py-0.5 text-[11px] text-muted">
          {leads.length}
        </span>
      </div>
      <div
        ref={setNodeRef}
        data-stage-id={stage.id}
        className={`min-h-[160px] space-y-2.5 rounded-2xl border p-2.5 transition-colors ${
          isOver ? "border-accent-border bg-accent-soft" : "border-line bg-subtle"
        }`}
      >
        {leads.map((lead) => (
          <LeadCard
            key={lead.id}
            lead={lead}
            contact={lead.contact_id ? contacts.get(lead.contact_id) : undefined}
            disabled={busy}
            onOpen={() => onOpenLead(lead.id)}
            onMessages={() => lead.contact_id && onMessages(lead.contact_id)}
          />
        ))}
      </div>
    </section>
  );
}

export function ClientsBoard() {
  const router = useRouter();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [pipelineId, setPipelineId] = useState("");
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [search, setSearch] = useState("");
  const [touchFilter, setTouchFilter] = useState("active");
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [nextLeads, nextPipelines, nextContacts] = await Promise.all([
      api<Lead[]>("/leads"),
      api<Pipeline[]>("/pipelines"),
      // Cards show the channels a client is reachable on, which live on the contact.
      api<Contact[]>("/contacts"),
    ]);
    setLeads(nextLeads);
    setPipelines(nextPipelines);
    setContacts(nextContacts);
    setPipelineId(
      (current) =>
        current || nextPipelines.find((pipeline) => pipeline.entity_type === "lead")?.id || "",
    );
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        await load();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить воронку.");
      } finally {
        setLoaded(true);
      }
    })();
  }, [load]);

  const contactsById = new Map(contacts.map((contact) => [contact.id, contact]));
  const boards = pipelines.filter((pipeline) => pipeline.entity_type === "lead");
  const pipeline = pipelines.find((item) => item.id === pipelineId);
  const stages = [...(pipeline?.stages ?? [])].sort((a, b) => a.position - b.position);
  const boardLeads = leads.filter((lead) => lead.pipeline_id === pipelineId);
  const needle = search.trim().toLocaleLowerCase("ru-RU");
  const searchedLeads = needle
    ? boardLeads.filter((lead) => {
        const contact = lead.contact_id ? contactsById.get(lead.contact_id) : undefined;
        return [
          lead.title,
          lead.source ?? "",
          lead.notes ?? "",
          contact?.phone ?? "",
          contact?.whatsapp ?? "",
          contact?.telegram ?? "",
          contact?.instagram ?? "",
        ]
          .join(" ")
          .toLocaleLowerCase("ru-RU")
          .includes(needle);
      })
    : boardLeads;
  const visibleLeads = searchedLeads.filter((lead) => {
    if (touchFilter === "archive") return lead.touch_status === "ARCHIVED";
    if (touchFilter === "completed") return ["COMPLETED", "SENT"].includes(lead.touch_status ?? "");
    if (touchFilter === "needs_plan") return ["NEEDS_DATE", "NEEDS_PLAN"].includes(lead.touch_status ?? "") || (lead.status === "OPEN" && !lead.ai_paused && !lead.next_touch_at && (!lead.touch_status || ["PLANNED", "RETRY"].includes(lead.touch_status)));
    if (touchFilter === "stopped") return lead.ai_paused || ["CANCELLED", "PAUSED", "WAITING_REVIEW"].includes(lead.touch_status ?? "");
    return lead.touch_status !== "ARCHIVED";
  });

  /** Dragging only asks; the card moves once the backend — or the operator — says so. */
  async function move(event: DragEndEvent) {
    const targetStage = stages.find((stage) => stage.id === event.over?.id);
    const lead = leads.find((item) => item.id === event.active.id);
    if (!pipeline || !targetStage || !lead || lead.stage_id === targetStage.id) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<ToolResult>("/ai/tools/move_lead/invoke", {
        method: "POST",
        body: JSON.stringify({
          arguments: {
            lead_id: lead.id,
            target_pipeline_id: pipeline.id,
            target_stage_id: targetStage.id,
            reason: "Kanban drag-and-drop",
            expected_version: lead.version,
          },
          idempotency_key: crypto.randomUUID(),
        }),
      });
      if (
        result.status === "confirmation_required" &&
        result.pending_action_id &&
        result.expected_version !== undefined
      ) {
        setPending({
          id: result.pending_action_id,
          version: result.expected_version,
          toolKey: "move_lead",
          riskLevel: result.risk_level,
          preview: result.preview ?? {},
          warnings: result.warnings,
          expiresAt: result.expires_at,
        });
      } else if (result.status === "success") {
        await load();
      } else {
        setError("Backend не подтвердил перемещение. Карточка осталась на прежнем этапе.");
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Перемещение не удалось.");
    } finally {
      setBusy(false);
    }
  }

  if (!loaded) {
    return (
      <Panel className="flex min-h-48 items-center justify-center gap-2 text-[13px] text-muted">
        <Loader2 className="animate-spin" size={18} />
        Загружаем воронку…
      </Panel>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatBar leads={boardLeads} stages={stages} />
        <CustomSelect className="w-60" value={touchFilter} onChange={setTouchFilter} options={[
          { value: "active", label: "Все, кроме архива" },
          { value: "needs_plan", label: "Без плана / нужна дата" },
          { value: "completed", label: "Цепочка завершена" },
          { value: "stopped", label: "На паузе / без инициативы" },
          { value: "archive", label: "Архив: нет ответа" },
        ]} />

        {boards.length > 1 &&
          boards.map((board) => (
            <TabButton
              key={board.id}
              active={board.id === pipelineId}
              onClick={() => setPipelineId(board.id)}
            >
              {board.name}
            </TabButton>
          ))}

        {stages.length > 0 && (
          <label className="flex min-w-[200px] flex-1 items-center gap-2 rounded-[10px] border border-line bg-panel px-3 py-1.5 sm:max-w-sm">
            <Search size={15} className="shrink-0 text-muted" />
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Название, источник, телефон"
              className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-muted"
            />
            {needle && <span className="shrink-0 text-[11px] text-muted">{visibleLeads.length}</span>}
          </label>
        )}

        <button
          type="button"
          onClick={() => {
            if (stages.length > 0) setAdding(true);
            else router.push("/onboarding");
          }}
          className="ml-auto inline-flex shrink-0 items-center gap-2 rounded-[10px] bg-solid px-3 py-1.5 text-[12px] font-bold text-solid-fg transition-colors hover:bg-solid-hover"
        >
          <Plus size={15} />
          Добавить клиента
        </button>
      </div>

      {/* One line, and it earns it: it is the only place the board states that a card
          never moves on optimism alone. */}
      <p className="flex items-center gap-2 text-[11px] text-muted">
        {busy ? (
          <>
            <Loader2 className="animate-spin" size={12} />
            Backend проверяет tenant, permission и FSM…
          </>
        ) : (
          "Карточка меняет этап только после ответа backend или подтверждения HITL."
        )}
      </p>

      {error && (
        <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
          {error}
        </p>
      )}

      <DndContext onDragEnd={move}>
        {stages.length ? (
          <div className="flex gap-4 overflow-x-auto pb-4">
            {stages.map((stage) => (
              <StageColumn
                key={stage.id}
                stage={stage}
                leads={visibleLeads.filter((lead) => lead.stage_id === stage.id)}
                contacts={contactsById}
                busy={busy}
                onOpenLead={setSelectedLeadId}
                onMessages={(contactId) => router.push(`/messages?contact=${contactId}`)}
              />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={Workflow}
            title="Воронка ещё не создана"
            hint="Опишите бизнес в AI-онбординге — он предложит этапы и применит их только после вашего подтверждения."
          />
        )}
      </DndContext>

      {adding && stages.length > 0 && (
        <AddClientDialog
          pipelineId={pipelineId}
          stages={stages}
          onClose={() => setAdding(false)}
          onCreated={() => {
            setAdding(false);
            load().catch((reason: unknown) =>
              setError(reason instanceof Error ? reason.message : "Не удалось обновить воронку."),
            );
          }}
        />
      )}

      <PendingActionModal
        action={pending}
        onClose={() => setPending(null)}
        onResolved={(decision) => {
          setPending(null);
          if (decision === "confirmed") {
            load().catch((reason: unknown) =>
              setError(reason instanceof Error ? reason.message : "Не удалось обновить воронку."),
            );
          }
        }}
      />
      {selectedLeadId && (
        <ClientDrawer
          leadId={selectedLeadId}
          onClose={() => setSelectedLeadId(null)}
          onUpdated={() => void load()}
        />
      )}
    </div>
  );
}
