"use client";

import {
  Download,
  FileSpreadsheet,
  LayoutGrid,
  List,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Users,
  Workflow,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { PendingActionModal } from "@/components/pending-action-modal";
import { useWorkspaceSearch } from "@/components/layout/workspace-shell";
import { Button, Segmented } from "@/components/ui/controls";
import { Menu } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { Lead, PendingAction, Stage, ToolResult } from "@/lib/contracts";
import { AddClientSheet } from "./add-client-sheet";
import { BroadcastSheet } from "./broadcast-sheet";
import { BulkBar } from "./bulk-bar";
import { ClientDetail } from "./client-detail";
import { ClientFilterButton } from "./client-filters";
import { ClientCards, ClientListSkeleton, ClientTable } from "./client-list";
import { ClientsBoard } from "./clients-board";
import {
  EMPTY_FILTERS,
  applyFilters,
  buildRows,
  countActiveFilters,
  rowsToCsv,
  type ClientFilters,
  type ClientRow,
} from "./model";
import { useClients, useOwners } from "./use-clients";

type View = "list" | "board";
type Bucket = "all" | "new" | "working";

/** The touch-state scopes the funnel has always offered, kept verbatim. */
const SCOPES = [
  { value: "active", label: "Все, кроме архива" },
  { value: "needs_plan", label: "Без плана / нужна дата" },
  { value: "completed", label: "Цепочка завершена" },
  { value: "stopped", label: "На паузе / без инициативы" },
  { value: "archive", label: "Архив: нет ответа" },
] as const;

type Scope = (typeof SCOPES)[number]["value"];

function inScope(lead: Lead, scope: Scope): boolean {
  if (scope === "archive") return lead.touch_status === "ARCHIVED";
  if (scope === "completed") return ["COMPLETED", "SENT"].includes(lead.touch_status ?? "");
  if (scope === "needs_plan")
    return (
      ["NEEDS_DATE", "NEEDS_PLAN"].includes(lead.touch_status ?? "") ||
      (lead.status === "OPEN" &&
        !lead.ai_paused &&
        !lead.next_touch_at &&
        (!lead.touch_status || ["PLANNED", "RETRY"].includes(lead.touch_status)))
    );
  if (scope === "stopped")
    return lead.ai_paused || ["CANCELLED", "PAUSED", "WAITING_REVIEW"].includes(lead.touch_status ?? "");
  return lead.touch_status !== "ARCHIVED";
}

function download(name: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/**
 * Клиенты.
 *
 * One screen over one entity: these rows are the organization's leads, read
 * from `/leads`, and both shapes below — the list and the funnel — render the
 * same records. Nothing is cached in a second store, so a change made in the
 * card is on the board after the next load and vice versa.
 */
export function ClientsScreen({ initialView = "list" }: { initialView?: View }) {
  const router = useRouter();
  const { query, setQuery, openAI } = useWorkspaceSearch();
  const { leads, contacts, pipelines, customFields, loading, error, reload } = useClients();
  const { owners, canReadMembers, byMembership } = useOwners();

  const [view, setView] = useState<View>(initialView);
  const [scope, setScope] = useState<Scope>("active");
  const [bucket, setBucket] = useState<Bucket>("all");
  const [filters, setFilters] = useState<ClientFilters>(EMPTY_FILTERS);
  const [pipelineId, setPipelineId] = useState("");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [openId, setOpenId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [broadcasting, setBroadcasting] = useState(false);
  const [queue, setQueue] = useState<PendingAction[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "warn" | "danger" | "info"; text: string } | null>(null);

  const boards = useMemo(() => pipelines.filter((item) => item.entity_type === "lead"), [pipelines]);
  const activePipelineId = pipelineId || boards[0]?.id || "";
  const stages: Stage[] = useMemo(() => {
    const board = boards.find((item) => item.id === activePipelineId);
    return [...(board?.stages ?? [])].sort((a, b) => a.position - b.position);
  }, [boards, activePipelineId]);
  const firstStageId = stages[0]?.id;

  const allRows = useMemo(
    () => buildRows(leads, contacts, pipelines, byMembership),
    [leads, contacts, pipelines, byMembership],
  );

  // Metrics are computed before the bucket and the filter panel narrow anything,
  // so the three numbers stay put while you click through them.
  const scoped = useMemo(
    () => allRows.filter((row) => row.lead.pipeline_id === activePipelineId && inScope(row.lead, scope)),
    [allRows, activePipelineId, scope],
  );
  const openStageIds = useMemo(
    () => new Set(stages.filter((s) => s.type === "OPEN" && s.id !== firstStageId).map((s) => s.id)),
    [stages, firstStageId],
  );
  const metrics = useMemo(
    () => ({
      all: scoped.length,
      new: scoped.filter((row) => row.lead.stage_id === firstStageId).length,
      working: scoped.filter((row) => openStageIds.has(row.lead.stage_id)).length,
    }),
    [scoped, firstStageId, openStageIds],
  );

  const visible = useMemo(() => {
    const bucketed =
      bucket === "new"
        ? scoped.filter((row) => row.lead.stage_id === firstStageId)
        : bucket === "working"
          ? scoped.filter((row) => openStageIds.has(row.lead.stage_id))
          : scoped;
    return applyFilters(bucketed, filters, query);
  }, [scoped, bucket, firstStageId, openStageIds, filters, query]);

  const sources = useMemo(
    () => [...new Set(allRows.map((row) => row.source).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ru")),
    [allRows],
  );

  // Selection always means "selected and currently visible": acting on a row
  // the filter has hidden is the kind of surprise that loses trust in a CRM.
  const picked = useMemo(() => visible.filter((row) => selected.has(row.id)), [visible, selected]);

  const toggle = (id: string, next: boolean) =>
    setSelected((current) => {
      const draft = new Set(current);
      if (next) draft.add(id);
      else draft.delete(id);
      return draft;
    });

  const clearSelection = () => setSelected(new Set());

  async function refresh() {
    try {
      await reload();
    } catch (reason) {
      setNotice({ tone: "danger", text: reason instanceof Error ? reason.message : "Не удалось обновить список." });
    }
  }

  /** The confirmed path for a stage change. Identical for a drag, a bulk move
   *  and the card's own selector, so all three are equally reviewable. */
  async function requestMove(leadId: string, stageId: string, version: number) {
    const result = await api<ToolResult>("/ai/tools/move_lead/invoke", {
      method: "POST",
      body: JSON.stringify({
        arguments: {
          lead_id: leadId,
          target_pipeline_id: activePipelineId,
          target_stage_id: stageId,
          reason: "Изменение этапа оператором",
          expected_version: version,
        },
        idempotency_key: crypto.randomUUID(),
      }),
    });
    if (result.status === "confirmation_required" && result.pending_action_id && result.expected_version !== undefined) {
      setQueue((current) => [
        ...current,
        {
          id: result.pending_action_id!,
          version: result.expected_version!,
          toolKey: "move_lead",
          riskLevel: result.risk_level,
          preview: result.preview ?? {},
          warnings: result.warnings,
          expiresAt: result.expires_at,
        },
      ]);
    } else if (result.status !== "success") {
      throw new Error("Backend не подтвердил перемещение.");
    }
  }

  /** Runs `work` over the selection, reporting how many failed rather than
   *  stopping on the first one. */
  async function overSelection(work: (row: ClientRow) => Promise<void>, label: string) {
    if (picked.length === 0 || busy) return;
    setBusy(true);
    setNotice(null);
    let failures = 0;
    for (const row of picked) {
      try {
        await work(row);
      } catch {
        failures += 1;
      }
    }
    await refresh();
    setBusy(false);
    if (failures > 0) {
      setNotice({ tone: "warn", text: `${label}: не удалось для ${failures} из ${picked.length}.` });
    } else {
      clearSelection();
    }
  }

  const activeFilterCount = countActiveFilters(filters) + (bucket === "all" ? 0 : 1);
  const hasFunnel = stages.length > 0;

  const operations = [
    {
      label: "Править",
      icon: <Pencil size={15} strokeWidth={1.8} />,
      disabled: picked.length !== 1,
      hint: picked.length === 0 ? "выберите" : picked.length > 1 ? "только один" : undefined,
      onSelect: () => setOpenId(picked[0]?.id ?? null),
    },
    {
      label: "Рассылка",
      icon: <Send size={15} strokeWidth={1.8} />,
      disabled: picked.length === 0,
      hint: picked.length === 0 ? "выберите" : `${picked.length}`,
      onSelect: () => setBroadcasting(true),
    },
    {
      label: "Аналитика воронки",
      icon: <FileSpreadsheet size={15} strokeWidth={1.8} />,
      onSelect: () => router.push("/analytics"),
    },
    {
      label: `Выгрузить CSV (${visible.length})`,
      icon: <Download size={15} strokeWidth={1.8} />,
      disabled: visible.length === 0,
      onSelect: () => download("clients.csv", rowsToCsv(visible), "text/csv;charset=utf-8"),
    },
    "separator" as const,
    {
      label: "Импорт и настройка через ИИ",
      icon: <Sparkles size={15} strokeWidth={1.8} />,
      onSelect: openAI,
    },
    {
      label: "Обновить список",
      icon: <RefreshCw size={15} strokeWidth={1.8} />,
      onSelect: () => void refresh(),
    },
  ];

  const rowActions = {
    onOpen: (row: ClientRow) => setOpenId(row.id),
    onMessage: (row: ClientRow) => row.contact && router.push(`/messages?contact=${row.contact.id}`),
    onToggleAI: (row: ClientRow) => {
      void (async () => {
        setBusy(true);
        try {
          await api(`/leads/${row.id}/ai-control`, {
            method: "POST",
            body: JSON.stringify({
              paused: !row.lead.ai_paused,
              expected_version: row.lead.version,
              reason: row.lead.ai_paused ? "Resumed by operator" : "Paused by operator",
            }),
          });
          await refresh();
        } catch (reason) {
          setNotice({ tone: "danger", text: reason instanceof Error ? reason.message : "Не удалось изменить режим AI." });
        } finally {
          setBusy(false);
        }
      })();
    },
    onDelete: (row: ClientRow) => {
      if (!window.confirm(`Удалить карточку «${row.name}»? Это действие необратимо.`)) return;
      void (async () => {
        setBusy(true);
        try {
          await api(`/leads/${row.id}`, { method: "DELETE" });
          await refresh();
        } catch (reason) {
          setNotice({ tone: "danger", text: reason instanceof Error ? reason.message : "Не удалось удалить карточку." });
        } finally {
          setBusy(false);
        }
      })();
    },
  };

  return (
    <div className="flex flex-col gap-4">
      {/* --- Metrics + scope ------------------------------------------------ */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex gap-2">
          {(
            [
              ["all", "Всего", metrics.all],
              ["new", "Новые", metrics.new],
              ["working", "В работе", metrics.working],
            ] as const
          ).map(([key, label, value]) => (
            <button
              key={key}
              type="button"
              aria-pressed={bucket === key}
              onClick={() => setBucket((current) => (current === key ? "all" : key))}
              className={`flex min-w-[92px] flex-col items-start gap-0.5 rounded-[12px] border px-3 py-2 text-left transition-colors
                          ${bucket === key
                            ? "border-info-border bg-info-soft"
                            : "border-line bg-panel hover:bg-panel-subtle"}`}
            >
              <span className="text-[11.5px] text-muted">{label}</span>
              <b className="text-[19px] font-semibold leading-none tracking-[-.02em] text-heading">
                {loading ? "—" : value}
              </b>
            </button>
          ))}
        </div>

        <label className="min-w-0">
          <span className="sr-only">Что показывать</span>
          <select
            value={scope}
            onChange={(event) => setScope(event.target.value as Scope)}
            className="h-[34px] rounded-[10px] border border-line bg-panel px-2.5 text-[13px] text-fg outline-none transition-colors hover:bg-panel-hover"
          >
            {SCOPES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>

        {boards.length > 1 && (
          <label className="min-w-0">
            <span className="sr-only">Воронка</span>
            <select
              value={activePipelineId}
              onChange={(event) => setPipelineId(event.target.value)}
              className="h-[34px] rounded-[10px] border border-line bg-panel px-2.5 text-[13px] text-fg outline-none transition-colors hover:bg-panel-hover"
            >
              {boards.map((board) => (
                <option key={board.id} value={board.id}>
                  {board.name}
                </option>
              ))}
            </select>
          </label>
        )}

        <Button
          variant="primary"
          className="ml-auto"
          onClick={() => (hasFunnel ? setAdding(true) : router.push("/onboarding"))}
        >
          <Plus size={16} strokeWidth={2.2} />
          <span className="hidden sm:inline">Добавить клиента</span>
          <span className="sm:hidden">Добавить</span>
        </Button>
      </div>

      {/* --- Operations ----------------------------------------------------- */}
      <div className="flex flex-wrap items-center gap-2">
        <Segmented
          label="Вид"
          value={view}
          onChange={setView}
          className="w-[176px]"
          options={[
            { value: "list", label: "Список", icon: <List size={13} strokeWidth={2} /> },
            { value: "board", label: "Воронка", icon: <LayoutGrid size={13} strokeWidth={2} /> },
          ]}
        />

        {/* Operations sit behind one control on phones, spelled out on desktop. */}
        <div className="hidden items-center gap-2 lg:flex">
          <Button size="md" disabled={picked.length !== 1} onClick={() => setOpenId(picked[0]?.id ?? null)}>
            <Pencil size={14} strokeWidth={1.9} />
            Править
          </Button>
          <Button size="md" disabled={picked.length === 0} onClick={() => setBroadcasting(true)}>
            <Send size={14} strokeWidth={1.9} />
            Рассылка
          </Button>
          <Menu
            label="Отчёты"
            items={[
              {
                label: "Аналитика воронки",
                icon: <FileSpreadsheet size={15} strokeWidth={1.8} />,
                onSelect: () => router.push("/analytics"),
              },
              {
                label: `Выгрузить CSV (${visible.length})`,
                icon: <Download size={15} strokeWidth={1.8} />,
                disabled: visible.length === 0,
                onSelect: () => download("clients.csv", rowsToCsv(visible), "text/csv;charset=utf-8"),
              },
            ]}
            trigger={({ open, onClick, ref }) => (
              <Button ref={ref} onClick={onClick} aria-haspopup="menu" aria-expanded={open}>
                Отчёты
              </Button>
            )}
          />
          <Menu
            label="Другое"
            items={[
              { label: "Импорт и настройка через ИИ", icon: <Sparkles size={15} strokeWidth={1.8} />, onSelect: openAI },
              { label: "Настроить воронку", icon: <Workflow size={15} strokeWidth={1.8} />, onSelect: () => router.push("/onboarding") },
              { label: "Обновить список", icon: <RefreshCw size={15} strokeWidth={1.8} />, onSelect: () => void refresh() },
            ]}
            trigger={({ open, onClick, ref }) => (
              <Button ref={ref} onClick={onClick} aria-haspopup="menu" aria-expanded={open}>
                Другое
              </Button>
            )}
          />
        </div>

        <Menu
          label="Операции"
          items={operations}
          trigger={({ open, onClick, ref }) => (
            <Button ref={ref} onClick={onClick} aria-haspopup="menu" aria-expanded={open} aria-label="Операции" className="lg:hidden">
              <MoreHorizontal size={16} strokeWidth={1.9} />
            </Button>
          )}
        />

        <div className="ml-auto flex items-center gap-2">
          {activeFilterCount > 0 && (
            <button
              type="button"
              onClick={() => {
                setFilters(EMPTY_FILTERS);
                setBucket("all");
              }}
              className="text-[12.5px] text-solid hover:underline"
            >
              Сбросить
            </button>
          )}
          <ClientFilterButton
            filters={filters}
            onApply={setFilters}
            stages={stages}
            owners={owners}
            canReadMembers={canReadMembers}
            sources={sources}
            customFields={customFields}
          />
        </div>
      </div>

      {/* Search lives in the toolbar; on phones there is no room for it there. */}
      <label className="relative flex items-center sm:hidden">
        <span className="sr-only">Поиск клиента</span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Поиск: имя, телефон, email…"
          className="h-11 w-full rounded-[12px] border border-line bg-panel px-3.5 text-[14px] text-fg outline-none placeholder:text-faint"
        />
      </label>

      {notice && (
        <p
          role="status"
          className={`rounded-[10px] border p-3 text-[13px] ${
            notice.tone === "danger"
              ? "border-danger-border bg-danger-soft text-danger"
              : notice.tone === "warn"
                ? "border-warn-border bg-warn-soft text-warn"
                : "border-info-border bg-info-soft text-solid"
          }`}
        >
          {notice.text}
        </p>
      )}

      {/* --- Content -------------------------------------------------------- */}
      {loading ? (
        <ClientListSkeleton />
      ) : error ? (
        <Empty
          icon={<Users size={26} strokeWidth={1.6} />}
          title="Не удалось загрузить клиентов"
          hint={error}
          action={
            <Button variant="primary" onClick={() => void refresh()}>
              <RefreshCw size={15} strokeWidth={1.9} />
              Повторить
            </Button>
          }
        />
      ) : !hasFunnel ? (
        <Empty
          icon={<Workflow size={26} strokeWidth={1.6} />}
          title="Воронка ещё не создана"
          hint="Опишите бизнес в AI-онбординге — он предложит этапы и применит их только после вашего подтверждения."
          action={
            <>
              <Button variant="primary" onClick={() => router.push("/onboarding")}>
                <Sparkles size={15} strokeWidth={1.9} />
                Настроить воронку с AI
              </Button>
              <Button onClick={openAI}>Спросить ассистента</Button>
            </>
          }
        />
      ) : visible.length === 0 ? (
        <Empty
          icon={<Users size={26} strokeWidth={1.6} />}
          title={query || activeFilterCount > 0 ? "Ничего не найдено" : "Клиентов пока нет"}
          hint={
            query || activeFilterCount > 0
              ? "Измените запрос или снимите фильтры — записи никуда не делись."
              : "Добавьте первого клиента вручную или импортируйте базу через ассистента."
          }
          action={
            query || activeFilterCount > 0 ? (
              <Button
                onClick={() => {
                  setQuery("");
                  setFilters(EMPTY_FILTERS);
                  setBucket("all");
                }}
              >
                Сбросить фильтры
              </Button>
            ) : (
              <Button variant="primary" onClick={() => setAdding(true)}>
                <Plus size={15} strokeWidth={2.2} />
                Добавить клиента
              </Button>
            )
          }
        />
      ) : view === "list" ? (
        <>
          <ClientTable
            rows={visible}
            selected={selected}
            onSelect={toggle}
            onSelectAll={(next) => setSelected(next ? new Set(visible.map((row) => row.id)) : new Set())}
            actions={rowActions}
          />
          <ClientCards
            rows={visible}
            selected={selected}
            onSelect={toggle}
            actions={rowActions}
            selecting={selected.size > 0}
          />
          <p className="text-[12px] text-faint">
            Показано {visible.length} из {scoped.length}. Карточка меняет этап только после ответа backend или
            подтверждения оператором.
          </p>
        </>
      ) : (
        <ClientsBoard
          rows={visible}
          stages={stages}
          busy={busy}
          onOpen={(row) => setOpenId(row.id)}
          onMove={(leadId, stageId, version) => {
            void (async () => {
              setBusy(true);
              try {
                await requestMove(leadId, stageId, version);
                await refresh();
              } catch (reason) {
                setNotice({ tone: "danger", text: reason instanceof Error ? reason.message : "Перемещение не удалось." });
              } finally {
                setBusy(false);
              }
            })();
          }}
        />
      )}

      {picked.length > 0 && (
        <BulkBar
          count={picked.length}
          stages={stages}
          owners={owners}
          canReadMembers={canReadMembers}
          anyActive={picked.some((row) => !row.lead.ai_paused)}
          busy={busy}
          onClear={clearSelection}
          onAssign={(membershipId) =>
            void overSelection(
              (row) =>
                api(`/leads/${row.id}`, {
                  method: "PATCH",
                  body: JSON.stringify({
                    responsible_membership_id: membershipId,
                    expected_version: row.lead.version,
                  }),
                }).then(() => undefined),
              "Назначение",
            )
          }
          onMove={(stageId) =>
            void overSelection(
              (row) => requestMove(row.id, stageId, row.lead.version),
              "Перемещение",
            )
          }
          onToggleAI={(paused) =>
            void overSelection(
              (row) =>
                api(`/leads/${row.id}/ai-control`, {
                  method: "POST",
                  body: JSON.stringify({
                    paused,
                    expected_version: row.lead.version,
                    reason: paused ? "Bulk pause by operator" : "Bulk resume by operator",
                  }),
                }).then(() => undefined),
              "Изменение режима AI",
            )
          }
          onBroadcast={() => setBroadcasting(true)}
          onDelete={() => {
            if (!window.confirm(`Удалить ${picked.length} карточек? Это действие необратимо.`)) return;
            void overSelection((row) => api(`/leads/${row.id}`, { method: "DELETE" }).then(() => undefined), "Удаление");
          }}
        />
      )}

      {adding && hasFunnel && (
        <AddClientSheet
          pipelineId={activePipelineId}
          stages={stages}
          owners={owners}
          canReadMembers={canReadMembers}
          sources={sources}
          onClose={() => setAdding(false)}
          onCreated={() => {
            setAdding(false);
            void refresh();
          }}
        />
      )}

      {broadcasting && (
        <BroadcastSheet
          rows={picked}
          onClose={() => setBroadcasting(false)}
          onStaged={(actions) => {
            setBroadcasting(false);
            setQueue((current) => [...current, ...actions]);
            setNotice({
              tone: "info",
              text: `Подготовлено сообщений: ${actions.length}. Подтвердите каждое — без подтверждения ничего не уходит.`,
            });
          }}
        />
      )}

      {openId && (
        <ClientDetail
          leadId={openId}
          stages={stages}
          onClose={() => setOpenId(null)}
          onUpdated={() => void refresh()}
          onRequestMove={requestMove}
        />
      )}

      <PendingActionModal
        action={queue[0] ?? null}
        onClose={() => setQueue((current) => current.slice(1))}
        onResolved={(decision) => {
          setQueue((current) => current.slice(1));
          if (decision === "confirmed") void refresh();
        }}
      />
    </div>
  );
}

function Empty({
  icon,
  title,
  hint,
  action,
}: {
  icon: React.ReactNode;
  title: string;
  hint: string;
  action: React.ReactNode;
}) {
  return (
    <div className="grid place-items-center rounded-[16px] border border-line bg-panel px-6 py-14 text-center shadow-panel">
      <div className="max-w-[420px]">
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-panel-subtle text-muted">{icon}</span>
        <h2 className="mt-3.5 text-[16px] font-semibold tracking-[-.01em] text-heading">{title}</h2>
        <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{hint}</p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">{action}</div>
      </div>
    </div>
  );
}
