"use client";

import { LayoutGrid, List, RefreshCw, Search, Users } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useOrganizationBranch } from "@/components/layout/branch-context";
import { useWorkspaceSearch } from "@/components/layout/workspace-shell";
import { Avatar, Button, Pill, Segmented } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { AlfaCustomer, AlfaLead } from "@/lib/contracts";

type Kind = "customers" | "leads";
type View = "list" | "board";
type Item = AlfaCustomer | AlfaLead;

function text(values: readonly string[]): string {
  return values.filter(Boolean).join(", ") || "—";
}

function money(value: string | null): string {
  if (value === null || value === "") return "—";
  const amount = Number(value);
  return Number.isFinite(amount)
    ? new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(amount)
    : value;
}

function statusOf(item: Item): string {
  if (item.kind === "CUSTOMER") return item.study_status_name || "Без статуса";
  return item.lead_status_names[0] || "Без этапа";
}

function searchText(item: Item): string {
  const specific =
    item.kind === "CUSTOMER"
      ? [...item.group_names, ...item.teacher_names, item.study_status_name ?? ""]
      : [...item.lead_status_names, item.lead_source_name ?? "", item.pipeline_name ?? ""];
  return [
    item.name,
    ...item.phones,
    ...item.emails,
    ...item.addresses,
    item.note ?? "",
    item.assigned_name ?? "",
    ...specific,
  ]
    .join(" ")
    .toLocaleLowerCase("ru-RU");
}

function Detail({ item, onClose }: { item: Item; onClose: () => void }) {
  const common: Array<[string, string]> = [
    ["ID AlfaCRM", item.external_id],
    ["Филиал", item.branch_name],
    ["Телефоны", text(item.phones)],
    ["E-mail", text(item.emails)],
    ["Адреса", text(item.addresses)],
    ["Сайты", text(item.websites)],
    ["Дата рождения", item.date_of_birth || "—"],
    ["Пол", item.gender || "—"],
    ["Ответственный", item.assigned_name || "—"],
    ["Создано", item.created_at || "—"],
    ["Обновлено", item.updated_at || "—"],
  ];
  const specific: Array<[string, string]> =
    item.kind === "CUSTOMER"
      ? [
          ["Статус обучения", item.study_status_name || "—"],
          ["Группы", text(item.group_names)],
          ["Педагоги", text(item.teacher_names)],
          ["Баланс", money(item.balance)],
          ["Остаток занятий", item.paid_lesson_count === null ? "—" : String(item.paid_lesson_count)],
          ["Последнее посещение", item.last_attend_date || "—"],
          ["Следующий урок", item.next_lesson_date || "—"],
          ["Оплачено до", item.paid_till || "—"],
          ["Причина отказа", item.reject_name || "—"],
        ]
      : [
          ["Этап", text(item.lead_status_names)],
          ["Источник", item.lead_source_name || "—"],
          ["Воронка", item.pipeline_name || "—"],
          ["Причина отказа", item.reject_name || "—"],
        ];

  return (
    <Sheet
      variant="panel"
      title={item.name}
      subtitle={`Карточка ${item.kind === "CUSTOMER" ? "клиента" : "лида"} AlfaCRM`}
      onClose={onClose}
    >
      <dl className="space-y-0 text-[13px]">
        {[...specific, ...common].map(([label, value]) => (
          <div key={label} className="grid grid-cols-[150px_minmax(0,1fr)] gap-4 border-b border-line py-3 last:border-0">
            <dt className="text-muted">{label}</dt>
            <dd className="break-words font-medium text-fg">{value}</dd>
          </div>
        ))}
      </dl>
      {item.note && (
        <section className="mt-5 rounded-xl border border-line bg-panel-subtle p-4">
          <h3 className="text-[12px] font-semibold text-muted">Примечание AlfaCRM</h3>
          <p className="mt-2 whitespace-pre-wrap text-[13px] leading-relaxed text-fg">{item.note}</p>
        </section>
      )}
    </Sheet>
  );
}

function ListView({ items, onOpen }: { items: Item[]; onOpen: (item: Item) => void }) {
  return (
    <Panel className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[980px] text-left text-[12.5px]">
          <thead className="border-b border-line bg-panel-subtle text-muted">
            <tr>
              <th className="px-4 py-3 font-medium">Имя</th>
              <th className="px-4 py-3 font-medium">Контакты</th>
              <th className="px-4 py-3 font-medium">{items[0]?.kind === "LEAD" ? "Этап" : "Статус обучения"}</th>
              <th className="px-4 py-3 font-medium">{items[0]?.kind === "LEAD" ? "Источник" : "Группы"}</th>
              <th className="px-4 py-3 font-medium">Ответственный</th>
              <th className="px-4 py-3 font-medium">Филиал</th>
              <th className="px-4 py-3 font-medium">ID AlfaCRM</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr
                key={item.id}
                tabIndex={0}
                onClick={() => onOpen(item)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") onOpen(item);
                }}
                className="cursor-pointer border-b border-line outline-none last:border-0 hover:bg-panel-hover focus:bg-selected"
              >
                <td className="px-4 py-3">
                  <span className="flex items-center gap-3">
                    <Avatar name={item.name} size={32} />
                    <b className="max-w-64 truncate text-fg">{item.name}</b>
                  </span>
                </td>
                <td className="px-4 py-3 text-muted">
                  <span className="block">{item.phones[0] || "Нет телефона"}</span>
                  {item.emails[0] && <span className="block text-faint">{item.emails[0]}</span>}
                </td>
                <td className="px-4 py-3"><Pill tone={item.kind === "LEAD" ? "info" : "success"}>{statusOf(item)}</Pill></td>
                <td className="max-w-72 px-4 py-3 text-muted">
                  {item.kind === "LEAD" ? item.lead_source_name || "—" : text(item.group_names)}
                </td>
                <td className="px-4 py-3 text-muted">{item.assigned_name || "Не назначен"}</td>
                <td className="px-4 py-3 text-muted">{item.branch_name}</td>
                <td className="px-4 py-3 font-mono text-faint">{item.external_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function BoardView({ items, onOpen }: { items: AlfaLead[]; onOpen: (item: AlfaLead) => void }) {
  const columns = useMemo(() => {
    const map = new Map<string, AlfaLead[]>();
    for (const item of items) {
      const status = statusOf(item);
      map.set(status, [...(map.get(status) ?? []), item]);
    }
    return [...map.entries()];
  }, [items]);
  return (
    <div className="flex min-h-[440px] gap-3 overflow-x-auto pb-2">
      {columns.map(([label, rows]) => (
        <section key={label} className="w-[300px] shrink-0 rounded-2xl border border-line bg-panel-subtle p-3">
          <header className="mb-3 flex items-center justify-between gap-2 px-1">
            <h2 className="truncate text-[13px] font-semibold text-heading">{label}</h2>
            <Pill tone="quiet">{rows.length}</Pill>
          </header>
          <div className="space-y-2">
            {rows.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onOpen(item)}
                className="w-full rounded-xl border border-line bg-panel p-3 text-left shadow-panel transition-colors hover:bg-panel-hover"
              >
                <span className="block truncate text-[13px] font-semibold text-fg">{item.name}</span>
                <span className="mt-1 block text-[12px] text-muted">{item.phones[0] || "Нет телефона"}</span>
                <span className="mt-2 block truncate text-[11.5px] text-faint">{item.branch_name} · {item.assigned_name || "Без ответственного"}</span>
              </button>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

export function AlfaPeopleScreen({ kind, initialView }: { kind: Kind; initialView: View }) {
  const { query, setQuery } = useWorkspaceSearch();
  const { selectedBranchId } = useOrganizationBranch();
  const [items, setItems] = useState<Item[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [view, setView] = useState<View>(kind === "customers" ? "list" : initialView);
  const [open, setOpen] = useState<Item | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const branch = selectedBranchId ? `?branch_id=${encodeURIComponent(selectedBranchId)}` : "";
      setItems(await api<Item[]>(`/alfacrm/${kind}${branch}`));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить данные AlfaCRM.");
    } finally {
      setLoading(false);
    }
  }, [kind, selectedBranchId]);

  useEffect(() => {
    let active = true;
    const branch = selectedBranchId ? `?branch_id=${encodeURIComponent(selectedBranchId)}` : "";
    void api<Item[]>(`/alfacrm/${kind}${branch}`)
      .then((next) => {
        if (!active) return;
        setItems(next);
        setError("");
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить данные AlfaCRM.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [kind, selectedBranchId]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase("ru-RU");
    return needle ? items.filter((item) => searchText(item).includes(needle)) : items;
  }, [items, query]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {kind === "leads" && (
            <Segmented
              label="Вид"
              value={view}
              onChange={setView}
              className="w-[176px]"
              options={[
                { value: "list", label: "Список", icon: <List size={13} /> },
                { value: "board", label: "Воронка", icon: <LayoutGrid size={13} /> },
              ]}
            />
          )}
          <Pill tone="quiet">AlfaCRM · {filtered.length}</Pill>
          {kind === "leads" && <Pill tone="warn">Только вручную</Pill>}
        </div>
        <Button onClick={() => void load()} busy={loading}><RefreshCw size={14} />Обновить</Button>
      </div>

      <label className="relative flex items-center sm:hidden">
        <Search size={16} className="absolute left-3 text-faint" />
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Поиск по данным AlfaCRM…"
          className="h-11 w-full rounded-xl border border-line bg-panel pl-10 pr-3 text-[14px] text-fg outline-none"
        />
      </label>

      {loading ? (
        <Panel className="h-72 animate-pulse bg-panel-subtle"><span className="sr-only">Загрузка…</span></Panel>
      ) : error ? (
        <Panel className="grid min-h-64 place-items-center p-6 text-center">
          <div><p className="text-[14px] font-semibold text-danger">{error}</p><Button className="mt-4" onClick={() => void load()}>Повторить</Button></div>
        </Panel>
      ) : filtered.length === 0 ? (
        <Panel className="grid min-h-64 place-items-center p-6 text-center text-muted">
          <div><Users className="mx-auto mb-3" size={28} /><p>{query ? "Ничего не найдено" : kind === "customers" ? "Клиенты AlfaCRM не импортированы" : "Лиды AlfaCRM не импортированы"}</p></div>
        </Panel>
      ) : kind === "leads" && view === "board" ? (
        <BoardView items={filtered as AlfaLead[]} onOpen={setOpen} />
      ) : (
        <ListView items={filtered} onOpen={setOpen} />
      )}

      {open && <Detail item={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
