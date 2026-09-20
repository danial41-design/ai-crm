"use client";

import { LayoutGrid, List, Plus, RefreshCw, Sparkles, Users, Workflow } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { PendingActionModal } from "@/components/pending-action-modal";
import { useWorkspaceSearch } from "@/components/layout/workspace-shell";
import { useSession } from "@/components/layout/session";
import { Button, Segmented } from "@/components/ui/controls";
import { api } from "@/lib/api";
import type { PendingAction, Stage, ToolResult } from "@/lib/contracts";
import { BroadcastSheet } from "./broadcast-sheet";
import { BulkBar } from "./bulk-bar";
import { ClientDetail } from "./client-detail";
import { ClientFilterButton } from "./client-filters";
import { ClientFormModal } from "./client-form-modal";
import { ClientCards, ClientListSkeleton, ClientTable, type RowActions } from "./clients-table";
import { ClientsBoard } from "./clients-board";
import { ClientsPagination, PAGE_SIZES } from "./clients-pagination";
import { ClientsQuickFilters } from "./clients-quick-filters";
import { ClientsToolbar } from "./clients-toolbar";
import { useColumns } from "./columns";
import { PickSheet } from "./pick-sheet";
import {
  EMPTY_FILTERS,
  QUICK_FILTERS,
  applyFilters,
  buildRows,
  countActiveFilters,
  matchesQuick,
  rowsToCsv,
  sortRows,
  type ClientFilters,
  type ClientRow,
  type QuickFilter,
  type Sort,
} from "./model";
import { useClients, useOwners } from "./use-clients";

type View = "list" | "board";
type Form = { mode: "create" } | { mode: "edit"; row: ClientRow };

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
 *
 * Paging, sorting and filtering happen over the rows already in memory. That is
 * deliberate rather than an omission: `GET /leads` returns a flat array capped
 * at 2000, the funnel needs every card at once to draw the columns, and giving
 * the endpoint a paged envelope would change a response shape other callers
 * already depend on.
 */
export function ClientsScreen({ initialView = "list" }: { initialView?: View }) {
  const router = useRouter();
  const requestedLeadId = useSearchParams().get("lead");
  const requestedContactId = useSearchParams().get("contact");
  const { query, setQuery, openAI } = useWorkspaceSearch();
  const { leads, contacts, pipelines, companies, customFields, contactFields, loading, error, reload } = useClients();
  const { owners, canReadMembers, byMembership } = useOwners();
  // Controls the member would be refused are hidden rather than shown and
  // rejected. The endpoints behind them check the same permissions.
  const { can } = useSession();
  const { visible: columns, toggle: toggleColumn, reset: resetColumns } = useColumns();

  const [view, setView] = useState<View>(initialView);
  const [quick, setQuick] = useState<QuickFilter>("current");
  const [filters, setFilters] = useState<ClientFilters>(EMPTY_FILTERS);
  const [sort, setSort] = useState<Sort>(null);
  const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
  const [pipelineId, setPipelineId] = useState("");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [openId, setOpenId] = useState<string | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [picking, setPicking] = useState<"owner" | "stage" | null>(null);
  const [broadcasting, setBroadcasting] = useState(false);
  const [queue, setQueue] = useState<PendingAction[]>([]);
  const [busy, setBusy] = useState(false);
  const [showingStuck, setShowingStuck] = useState(false);
  const [notice, setNotice] = useState<{ tone: "warn" | "danger" | "info"; text: string } | null>(null);

  useEffect(() => {
    if (!requestedLeadId && !requestedContactId) return;
    const requested = leads.find(
      (lead) => lead.id === requestedLeadId || lead.contact_id === requestedContactId,
    );
    if (!requested) return;
    // A link from Messages must show the real card in its stage, not merely land
    // the operator on a filtered list where the lead may be invisible.
    setPipelineId(requested.pipeline_id);
    setView("board");
    setOpenId(requested.id);
  }, [leads, requestedContactId, requestedLeadId]);

  const boards = useMemo(() => pipelines.filter((item) => item.entity_type === "lead"), [pipelines]);
  const activePipelineId = pipelineId || boards[0]?.id || "";
  const stages: Stage[] = useMemo(() => {
    const board = boards.find((item) => item.id === activePipelineId);
    return [...(board?.stages ?? [])].sort((a, b) => a.position - b.position);
  }, [boards, activePipelineId]);

  const allRows = useMemo(
    () => buildRows(leads, contacts, pipelines, byMembership, companies),
    [leads, contacts, pipelines, byMembership, companies],
  );

  const onBoard = useMemo(
    () => allRows.filter((row) => row.lead.pipeline_id === activePipelineId),
    [allRows, activePipelineId],
  );

  // A touch is "stuck" only when the worker's concrete attempt time is more
  // than ten minutes behind.  Scheduled future work, paused cards and completed
  // conversations must never appear in this operational recovery list.
  const stuckRows = useMemo(() => {
    const cutoff = Date.now() - 10 * 60 * 1000;
    return onBoard.filter((row) => {
      const at = row.lead.next_touch_at ? new Date(row.lead.next_touch_at).getTime() : Number.NaN;
      return Number.isFinite(at) && at < cutoff && !row.lead.ai_paused && ["PLANNED", "RETRY"].includes(row.lead.touch_status ?? "");
    });
  }, [onBoard]);

  // Chip counts come from the whole board, before the chip itself or the filter
  // panel narrows anything — a count that changed as you clicked through them
  // would tell you nothing about where your clients are.
  const quickCounts = useMemo(
    () =>
      Object.fromEntries(
        QUICK_FILTERS.map((chip) => [
          chip.value,
          onBoard.filter((row) => matchesQuick(row, chip.value)).length,
        ]),
      ) as Record<QuickFilter, number>,
    [onBoard],
  );

  const filtered = useMemo(() => {
    if (showingStuck) return sortRows(applyFilters(stuckRows, filters, query), sort);
    const scoped = onBoard.filter((row) => matchesQuick(row, quick));
    return sortRows(applyFilters(scoped, filters, query), sort);
  }, [onBoard, stuckRows, showingStuck, quick, filters, query, sort]);

  // Paging is derived, not stored: any change to what is being paged through
  // resets to the first page without an effect that fights the render.
  const token = JSON.stringify([quick, filters, query, sort, pageSize, activePipelineId]);
  const [paged, setPaged] = useState({ token, page: 1 });
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const page = Math.min(paged.token === token ? paged.page : 1, pageCount);
  const pageRows = useMemo(
    () => filtered.slice((page - 1) * pageSize, page * pageSize),
    [filtered, page, pageSize],
  );

  const sources = useMemo(
    () => [...new Set(allRows.map((row) => row.source).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ru")),
    [allRows],
  );

  // Selection means "selected and still matching the filter" — acting on a row
  // the filter has hidden is the kind of surprise that loses trust in a CRM. It
  // deliberately spans pages: picking rows on page 1 and paging on keeps them.
  const picked = useMemo(() => filtered.filter((row) => selected.has(row.id)), [filtered, selected]);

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

  /** The confirmed path for a stage change. Identical for a drag, a bulk move,
   *  the edit form and the card, so all four are equally reviewable. */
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

  const assign = (membershipId: string | null) =>
    void overSelection(
      (row) =>
        api(`/leads/${row.id}`, {
          method: "PATCH",
          body: JSON.stringify({ responsible_membership_id: membershipId, expected_version: row.lead.version }),
        }).then(() => undefined),
      "Назначение",
    );

  const move = (stageId: string) =>
    void overSelection((row) => requestMove(row.id, stageId, row.lead.version), "Перемещение");

  const setAI = (paused: boolean) =>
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
    );

  const removeSelected = () => {
    if (!window.confirm(`Удалить ${picked.length} ${picked.length === 1 ? "карточку" : "карточек"}? Это действие необратимо.`)) return;
    void overSelection((row) => api(`/leads/${row.id}`, { method: "DELETE" }).then(() => undefined), "Удаление");
  };

  const activeFilterCount = countActiveFilters(filters) + (quick === "current" ? 0 : 1);
  const hasFunnel = stages.length > 0;
  const anyActive = picked.some((row) => !row.lead.ai_paused);

  const rowActions: RowActions = {
    onOpen: (row) => setOpenId(row.id),
    onEdit: (row) => setForm({ mode: "edit", row }),
    onMessage: (row) => row.contact && router.push(`/messages?contact=${row.contact.id}`),
    onToggleAI: (row) => {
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
    onDelete: (row) => {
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
      {/* --- View + funnel -------------------------------------------------- */}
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
      </div>

      {/* --- Actions -------------------------------------------------------- */}
      <ClientsToolbar
        selectedCount={picked.length}
        visibleCount={filtered.length}
        canCreate={can("leads.create")}
        canUpdate={can("leads.update")}
        canDelete={can("leads.delete")}
        canSend={can("messages.send")}
        anyActive={anyActive}
        busy={busy}
        canAdd={hasFunnel}
        columns={columns}
        onToggleColumn={toggleColumn}
        onResetColumns={resetColumns}
        onAdd={() => (hasFunnel ? setForm({ mode: "create" }) : router.push("/onboarding"))}
        onEdit={() => picked[0] && setForm({ mode: "edit", row: picked[0] })}
        onBroadcast={() => setBroadcasting(true)}
        onAnalytics={() => router.push("/analytics")}
        onExport={() => download("clients.csv", rowsToCsv(filtered), "text/csv;charset=utf-8")}
        onAssign={() => setPicking("owner")}
        onStage={() => setPicking("stage")}
        onToggleAI={() => setAI(anyActive)}
        onDelete={removeSelected}
        onConfigureFunnel={() => router.push("/onboarding")}
        onAskAI={openAI}
        onRefresh={() => void refresh()}
        stuckCount={stuckRows.length}
        showingStuck={showingStuck}
        onShowStuck={() => {
          setShowingStuck((current) => !current);
          setView("list");
          clearSelection();
        }}
        filter={
          <ClientFilterButton
            filters={filters}
            onApply={setFilters}
            stages={stages}
            owners={owners}
            canReadMembers={canReadMembers}
            companies={companies}
            sources={sources}
            customFields={customFields}
          />
        }
      />

      {/* --- Quick filters -------------------------------------------------- */}
      {view === "list" && hasFunnel && (
        <div className="flex flex-wrap items-center gap-2">
          <ClientsQuickFilters value={quick} counts={quickCounts} onChange={setQuick} />
          {(activeFilterCount > 0 || showingStuck) && (
            <button
              type="button"
              onClick={() => {
                setFilters(EMPTY_FILTERS);
                setQuick("current");
                setShowingStuck(false);
              }}
              className="shrink-0 text-[12.5px] text-solid transition-colors hover:underline"
            >
              Сбросить фильтры
            </button>
          )}
        </div>
      )}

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
      ) : view === "board" ? (
        <ClientsBoard
          rows={filtered}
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
      ) : filtered.length === 0 ? (
        <Empty
          icon={<Users size={26} strokeWidth={1.6} />}
          title={query || activeFilterCount > 0 ? "Ничего не найдено" : "Нет клиентов"}
          hint={
            query || activeFilterCount > 0
              ? "Измените запрос или снимите фильтры — записи никуда не делись."
              : "Добавьте первого клиента вручную или импортируйте существующую базу."
          }
          action={
            query || activeFilterCount > 0 ? (
              <Button
                onClick={() => {
                  setQuery("");
                  setFilters(EMPTY_FILTERS);
                  setQuick("current");
                }}
              >
                Сбросить фильтры
              </Button>
            ) : (
              <>
                <Button variant="primary" onClick={() => setForm({ mode: "create" })}>
                  <Plus size={15} strokeWidth={2.2} />
                  Добавить
                </Button>
                <Button onClick={openAI}>
                  <Sparkles size={15} strokeWidth={1.9} />
                  Импортировать через ИИ
                </Button>
              </>
            )
          }
        />
      ) : (
        <>
          <ClientTable
            rows={pageRows}
            columns={columns}
            selected={selected}
            sort={sort}
            onSort={setSort}
            onSelect={toggle}
            onSelectAll={(next) =>
              setSelected((current) => {
                const draft = new Set(current);
                for (const row of pageRows) {
                  if (next) draft.add(row.id);
                  else draft.delete(row.id);
                }
                return draft;
              })
            }
            actions={rowActions}
          />
          <ClientCards
            rows={pageRows}
            selected={selected}
            onSelect={toggle}
            actions={rowActions}
            selecting={selected.size > 0}
          />
          <ClientsPagination
            page={page}
            pageSize={pageSize}
            total={filtered.length}
            onPage={(next) => setPaged({ token, page: next })}
            onPageSize={setPageSize}
          />
        </>
      )}

      {picked.length > 0 && (
        <BulkBar
          count={picked.length}
          stages={stages}
          owners={owners}
          canReadMembers={canReadMembers}
          anyActive={anyActive}
          busy={busy}
          onClear={clearSelection}
          onAssign={assign}
          onMove={move}
          onToggleAI={setAI}
          onBroadcast={() => setBroadcasting(true)}
          onDelete={removeSelected}
        />
      )}

      {picking === "owner" && (
        <PickSheet
          title="Изменить ответственного"
          subtitle={`Будет применено к ${picked.length} выбранным.`}
          options={[
            { value: "__none__", label: "Не назначен" },
            ...owners.map((member) => ({
              value: member.membership_id,
              label: member.full_name || member.email,
              hint: member.full_name ? member.email : undefined,
            })),
          ]}
          onClose={() => setPicking(null)}
          onPick={(value) => {
            setPicking(null);
            assign(value === "__none__" ? null : value);
          }}
        />
      )}

      {picking === "stage" && (
        <PickSheet
          title="Изменить этап"
          subtitle={`Каждое перемещение нужно подтвердить — ${picked.length} выбрано.`}
          confirmLabel="Переместить"
          options={stages.map((stage) => ({ value: stage.id, label: stage.name }))}
          onClose={() => setPicking(null)}
          onPick={(value) => {
            setPicking(null);
            move(value);
          }}
        />
      )}

      {form && hasFunnel && (
        <ClientFormModal
          mode={form.mode}
          row={form.mode === "edit" ? form.row : undefined}
          pipelineId={activePipelineId}
          stages={stages}
          owners={owners}
          canReadMembers={canReadMembers}
          companies={companies}
          sources={sources}
          leadFields={customFields}
          contactFields={contactFields}
          onClose={() => setForm(null)}
          onSaved={() => {
            setForm(null);
            void refresh();
          }}
          onOpenExisting={(leadId) => {
            setForm(null);
            setOpenId(leadId);
          }}
          onRequestMove={requestMove}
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
