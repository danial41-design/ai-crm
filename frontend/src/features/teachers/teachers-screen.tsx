"use client";

import { GraduationCap, Plus, RefreshCw, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSession } from "@/components/layout/session";
import { Button } from "@/components/ui/controls";
import { Toast, useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import type { Teacher, TeacherDetail } from "@/lib/contracts";
import { ClientsPagination, PAGE_SIZES } from "@/features/clients/clients-pagination";
import { PickSheet } from "@/features/clients/pick-sheet";
import { TeacherFilterButton } from "./teacher-filter-panel";
import { TeacherFormModal } from "./teacher-form-modal";
import { TeacherProfile } from "./teacher-profile";
import { TeacherCards, TeachersSkeleton, TeachersTable, type RowActions } from "./teachers-table";
import { TeachersQuickFilters } from "./teachers-quick-filters";
import { TeachersToolbar } from "./teachers-toolbar";
import { EMPTY_FILTERS, countActiveFilters, pluralTeachers, type QuickFilter, type Sort, type TeacherFilters } from "./model";
import { useTeacherColumns } from "./columns";
import { useBranches, useManagers, useTeachers } from "./use-teachers";

type Form = { mode: "create" } | { mode: "edit"; teacher: Teacher };

/** Long enough that a burst of keystrokes is one request, short enough that the
 *  list still feels attached to the box. */
const SEARCH_DEBOUNCE = 350;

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
 * Педагоги.
 *
 * The roster lives on the server: paging, search, sorting and every filter are
 * query parameters, so the browser holds one page rather than the whole staff
 * list. Selection is per page for the same reason — acting on rows that were
 * never fetched is not something the operator could have reviewed.
 */
export function TeachersScreen() {
  const router = useRouter();
  const { branches, loaded: branchesLoaded } = useBranches();
  const { managers, canReadMembers, byMembership, myMembershipId } = useManagers();
  const { toast, show, dismiss } = useToast();
  // Hidden rather than shown-and-refused; the API checks the same keys.
  const { can } = useSession();
  const { visible: columns, toggle: toggleColumn, reset: resetColumns } = useTeacherColumns();

  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [quick, setQuick] = useState<QuickFilter>("current");
  const [filters, setFilters] = useState<TeacherFilters>(EMPTY_FILTERS);
  const [sort, setSort] = useState<Sort>({ key: "full_name", dir: "asc" });
  const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [openId, setOpenId] = useState<string | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [picking, setPicking] = useState<"branch" | "manager" | null>(null);
  const [busy, setBusy] = useState(false);

  // The debounce lives here rather than in the hook so the box stays responsive
  // while the query it drives lags behind by one interval.
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(typed), SEARCH_DEBOUNCE);
    return () => window.clearTimeout(timer);
  }, [typed]);

  // Paging is derived, not stored: any change to what is being paged through
  // resets to the first page without an effect chasing the render.
  const token = JSON.stringify([search, quick, filters, sort, pageSize]);
  const [paged, setPaged] = useState({ token, page: 1 });
  const page = paged.token === token ? paged.page : 1;

  const { teachers, total, loading, error, reload } = useTeachers({
    search,
    quick,
    filters,
    sort,
    page,
    pageSize,
    myMembershipId,
  });

  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const picked = useMemo(() => teachers.filter((item) => selected.has(item.id)), [teachers, selected]);
  const activeFilters = countActiveFilters(filters) + (quick === "current" ? 0 : 1);

  const toggle = (id: string, next: boolean) =>
    setSelected((current) => {
      const draft = new Set(current);
      if (next) draft.add(id);
      else draft.delete(id);
      return draft;
    });

  const clearSelection = useCallback(() => setSelected(new Set()), []);

  const refresh = useCallback(async () => {
    try {
      await reload();
    } catch {
      show("danger", "Не удалось обновить список.");
    }
  }, [reload, show]);

  /** Runs `work` across the selection, counting failures instead of stopping. */
  async function overSelection(work: (teacher: Teacher) => Promise<void>, done: string) {
    if (picked.length === 0 || busy) return;
    setBusy(true);
    let failures = 0;
    for (const teacher of picked) {
      try {
        await work(teacher);
      } catch {
        failures += 1;
      }
    }
    await refresh();
    setBusy(false);
    if (failures > 0) show("danger", `Не удалось обработать ${failures} из ${picked.length}.`);
    else {
      clearSelection();
      show("success", done);
    }
  }

  const patch = (teacher: Teacher, body: Record<string, unknown>) =>
    api(`/teachers/${teacher.id}`, { method: "PATCH", body: JSON.stringify(body) }).then(() => undefined);

  const archiveSelected = (archived: boolean) =>
    void overSelection(
      (teacher) => patch(teacher, { status: archived ? "ARCHIVED" : "ACTIVE" }),
      archived ? "Педагоги архивированы" : "Педагоги восстановлены",
    );

  const deleteSelected = () => {
    if (!window.confirm(`Удалить ${pluralTeachers(picked.length)}? Это действие необратимо.`)) return;
    void overSelection(
      (teacher) => api(`/teachers/${teacher.id}`, { method: "DELETE" }).then(() => undefined),
      "Педагоги удалены",
    );
  };

  const exportCsv = () => {
    const header = ["ФИО", "Пол", "Дата рождения", "Статус", "Контакты"];
    const lines = teachers.map((teacher) =>
      [
        teacher.full_name,
        teacher.gender ?? "",
        teacher.birth_date ?? "",
        teacher.status,
        teacher.contacts.map((contact) => contact.value).join(" / "),
      ]
        .map((cell) => (/[",;\n]/.test(cell) ? `"${cell.replaceAll('"', '""')}"` : cell))
        .join(";"),
    );
    download("teachers.csv", `﻿${[header.join(";"), ...lines].join("\r\n")}`, "text/csv;charset=utf-8");
  };

  const rowActions: RowActions = {
    onOpen: (teacher) => setOpenId(teacher.id),
    onEdit: (teacher) => setForm({ mode: "edit", teacher }),
    onSchedule: (teacher) => router.push(`/lessons?teacher=${encodeURIComponent(teacher.full_name)}`),
    onAssignLesson: (teacher) => router.push(`/lessons?teacher=${encodeURIComponent(teacher.full_name)}&new=1`),
    onArchive: (teacher, archived) => {
      void (async () => {
        setBusy(true);
        try {
          await patch(teacher, { status: archived ? "ARCHIVED" : "ACTIVE" });
          await refresh();
          show("success", archived ? "Педагог архивирован" : "Педагог восстановлен");
        } catch (reason) {
          show("danger", reason instanceof Error ? reason.message : "Не удалось изменить статус.");
        } finally {
          setBusy(false);
        }
      })();
    },
    onDelete: (teacher) => {
      if (!window.confirm(`Удалить педагога «${teacher.full_name}»? Это действие необратимо.`)) return;
      void (async () => {
        setBusy(true);
        try {
          await api(`/teachers/${teacher.id}`, { method: "DELETE" });
          await refresh();
          show("success", "Педагог удалён");
        } catch (reason) {
          show("danger", reason instanceof Error ? reason.message : "Не удалось удалить педагога.");
        } finally {
          setBusy(false);
        }
      })();
    },
  };

  const emptyBecauseOfFilters = Boolean(search || activeFilters > 0);

  return (
    <div className="flex flex-col gap-4">
      <TeachersToolbar
        selectedCount={picked.length}
        canCreate={can("teachers.create")}
        canUpdate={can("teachers.update")}
        canDelete={can("teachers.delete")}
        allArchived={picked.length > 0 && picked.every((item) => item.status === "ARCHIVED")}
        busy={busy}
        onAdd={() => setForm({ mode: "create" })}
        onEdit={() => picked[0] && setForm({ mode: "edit", teacher: picked[0] })}
        onReport={() => router.push("/analytics")}
        onExport={exportCsv}
        onAssignBranch={() => setPicking("branch")}
        onAssignManager={() => setPicking("manager")}
        onArchive={archiveSelected}
        onDelete={deleteSelected}
        onRefresh={() => void refresh()}
        columns={columns}
        onToggleColumn={toggleColumn}
        onResetColumns={resetColumns}
        filter={
          <TeacherFilterButton
            filters={filters}
            onApply={setFilters}
            branches={branches}
            managers={managers}
            canReadMembers={canReadMembers}
          />
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <TeachersQuickFilters value={quick} onChange={setQuick} />
        {activeFilters > 0 && (
          <button
            type="button"
            onClick={() => {
              setFilters(EMPTY_FILTERS);
              setQuick("current");
            }}
            className="shrink-0 text-[12.5px] text-solid transition-colors hover:underline"
          >
            Сбросить фильтры
          </button>
        )}
        <label className="relative ml-auto flex min-w-0 items-center">
          <span className="sr-only">Поиск педагога</span>
          <Search size={15} strokeWidth={1.9} className="pointer-events-none absolute left-3 text-faint" />
          <input
            type="search"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            placeholder="Поиск педагога…"
            className="h-[34px] w-full min-w-0 rounded-[10px] border border-line bg-panel pl-9 pr-3 text-[13px] text-fg outline-none transition-colors placeholder:text-faint hover:bg-panel-hover focus:bg-panel sm:w-[260px]"
          />
        </label>
      </div>

      {loading ? (
        <TeachersSkeleton />
      ) : error ? (
        <Empty
          title="Не удалось загрузить педагогов"
          hint={error}
          action={
            <Button variant="primary" onClick={() => void refresh()}>
              <RefreshCw size={15} strokeWidth={1.9} />
              Повторить
            </Button>
          }
        />
      ) : teachers.length === 0 ? (
        <Empty
          title={emptyBecauseOfFilters ? "Ничего не найдено" : "Педагоги пока не добавлены"}
          hint={
            emptyBecauseOfFilters
              ? "Измените запрос или снимите фильтры — записи никуда не делись."
              : "Добавьте первого педагога, чтобы назначать ему занятия и клиентов."
          }
          action={
            emptyBecauseOfFilters ? (
              <Button
                onClick={() => {
                  setTyped("");
                  setSearch("");
                  setFilters(EMPTY_FILTERS);
                  setQuick("current");
                }}
              >
                Сбросить фильтры
              </Button>
            ) : (
              <Button variant="primary" onClick={() => setForm({ mode: "create" })}>
                <Plus size={15} strokeWidth={2.2} />
                Добавить
              </Button>
            )
          }
        />
      ) : (
        <>
          <TeachersTable
            teachers={teachers}
            columns={columns}
            branches={branches}
            byMembership={byMembership}
            selected={selected}
            sort={sort}
            onSort={setSort}
            onSelect={toggle}
            onSelectAll={(next) =>
              setSelected((current) => {
                const draft = new Set(current);
                for (const teacher of teachers) {
                  if (next) draft.add(teacher.id);
                  else draft.delete(teacher.id);
                }
                return draft;
              })
            }
            actions={rowActions}
          />
          <TeacherCards
            teachers={teachers}
            selected={selected}
            onSelect={toggle}
            actions={rowActions}
            selecting={selected.size > 0}
          />
          <ClientsPagination
            page={Math.min(page, pageCount)}
            pageSize={pageSize}
            total={total}
            onPage={(next) => setPaged({ token, page: next })}
            onPageSize={setPageSize}
          />
        </>
      )}

      {picking === "branch" && (
        <PickSheet
          title="Назначить филиал"
          subtitle={
            branches.length === 0
              ? "В этой организации ещё нет филиалов — они появляются после импорта."
              : `Будет применено к ${pluralTeachers(picked.length)}.`
          }
          confirmLabel="Назначить"
          options={branches.map((branch) => ({ value: branch.id, label: branch.name }))}
          onClose={() => setPicking(null)}
          onPick={(value) => {
            setPicking(null);
            void overSelection((teacher) => patch(teacher, { branch_ids: [value] }), "Филиал назначен");
          }}
        />
      )}

      {picking === "manager" && (
        <PickSheet
          title="Изменить ответственного"
          subtitle={`Будет применено к ${pluralTeachers(picked.length)}.`}
          options={[
            { value: "__none__", label: "Не назначен" },
            ...managers.map((member) => ({
              value: member.membership_id,
              label: member.full_name || member.email,
              hint: member.full_name ? member.email : undefined,
            })),
          ]}
          onClose={() => setPicking(null)}
          onPick={(value) => {
            setPicking(null);
            void overSelection(
              (teacher) => patch(teacher, { responsible_membership_id: value === "__none__" ? null : value }),
              "Ответственный изменён",
            );
          }}
        />
      )}

      {form && (
        <TeacherFormModal
          mode={form.mode}
          teacher={form.mode === "edit" ? form.teacher : undefined}
          branches={branches}
          branchesLoaded={branchesLoaded}
          managers={managers}
          canReadMembers={canReadMembers}
          onClose={() => setForm(null)}
          onSaved={(saved, mode) => {
            setForm(null);
            void refresh();
            show("success", mode === "create" ? "Педагог добавлен" : `«${saved.full_name}» сохранён`);
          }}
        />
      )}

      {openId && (
        <TeacherProfile
          teacherId={openId}
          branches={branches}
          byMembership={byMembership}
          onClose={() => setOpenId(null)}
          onEdit={(detail: TeacherDetail) => {
            setOpenId(null);
            setForm({ mode: "edit", teacher: detail });
          }}
        />
      )}

      <Toast toast={toast} onDismiss={dismiss} />
    </div>
  );
}

function Empty({ title, hint, action }: { title: string; hint: string; action: React.ReactNode }) {
  return (
    <div className="grid place-items-center rounded-[16px] border border-line bg-panel px-6 py-14 text-center shadow-panel">
      <div className="max-w-[420px]">
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-panel-subtle text-muted">
          <GraduationCap size={26} strokeWidth={1.6} />
        </span>
        <h2 className="mt-3.5 text-[16px] font-semibold tracking-[-.01em] text-heading">{title}</h2>
        <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{hint}</p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">{action}</div>
      </div>
    </div>
  );
}
