"use client";

import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useOrganizationBranch } from "@/components/layout/branch-context";
import { Button, FIELD, Field, Pill } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { FinanceKind, FinancePage, FinanceRecord, FinanceSummary } from "@/lib/contracts";

const TABS: Array<[FinanceKind, string]> = [
  ["PAYMENT", "Платежи"], ["ACCOUNT", "Кассы"], ["PAYMENT_TYPE", "Типы оплат"],
  ["ITEM", "Статьи"], ["ITEM_CATEGORY", "Категории"], ["DISCOUNT", "Скидки"], ["BONUS", "Бонусы"],
];
const label = (kind: FinanceKind) => TABS.find(([key]) => key === kind)?.[1] ?? kind;
const money = (value: string | null) => value === null ? "—" : `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Number(value))} ₸`;
const day = (value: string | null) => value ? new Intl.DateTimeFormat("ru-RU").format(new Date(`${value}T00:00:00`)) : "—";

export function FinanceWorkspace() {
  const { selectedBranchId } = useOrganizationBranch();
  const [kind, setKind] = useState<FinanceKind>("PAYMENT");
  const [items, setItems] = useState<FinanceRecord[]>([]);
  const [summary, setSummary] = useState<FinanceSummary | null>(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [edit, setEdit] = useState<FinanceRecord | "new" | null>(null);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ kind, page_size: "100" });
      if (selectedBranchId) params.set("branch_id", selectedBranchId);
      if (query.trim()) params.set("query", query.trim());
      const suffix = selectedBranchId ? `?branch_id=${encodeURIComponent(selectedBranchId)}` : "";
      const [page, totals] = await Promise.all([api<FinancePage>(`/finance/records?${params}`), api<FinanceSummary>(`/finance/summary${suffix}`)]);
      setItems(page.items); setSummary(totals); setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось загрузить финансы."); }
    finally { setLoading(false); }
  }, [kind, query, selectedBranchId]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 150); return () => window.clearTimeout(timer); }, [load]);
  const remove = async (record: FinanceRecord) => {
    if (!window.confirm(`Удалить «${record.name}» только из IFlowCRM?`)) return;
    try { await api<unknown>(`/finance/records/${record.id}`, { method: "DELETE" }); await load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось удалить запись."); }
  };
  return <div className="space-y-4">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[["Доходы", summary?.income, "text-accent"], ["Расходы", summary?.expense, "text-danger"], ["Результат", summary?.net, "text-heading"], ["Операций", String(summary?.payments ?? 0), "text-heading"]].map(([title, value, tone]) => <Panel key={title} className="p-4"><span className="text-[12px] text-muted">{title}</span><b className={`mt-1 block text-[22px] ${tone}`}>{title === "Операций" ? value : money(value ?? null)}</b></Panel>)}</div>
    <div className="flex flex-wrap items-center justify-between gap-3"><div className="flex flex-wrap gap-2">{TABS.map(([key, name]) => <button key={key} type="button" onClick={() => setKind(key)} className={`rounded-xl border px-3 py-2 text-[12px] font-semibold ${kind === key ? "border-selected-border bg-selected text-heading" : "border-line text-muted hover:bg-subtle"}`}>{name}</button>)}</div><Button variant="primary" onClick={() => setEdit("new")}><Plus size={16} />Добавить</Button></div>
    <Panel className="overflow-hidden"><div className="border-b border-line p-3"><label className="relative block max-w-md"><Search size={15} className="absolute left-3 top-2.5 text-faint" /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Поиск по названию, клиенту, комментарию" className={`${FIELD} h-9 pl-9`} /></label></div>{error && <p className="m-3 rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}{loading ? <div className="grid min-h-64 place-items-center text-muted">Загрузка…</div> : items.length === 0 ? <div className="grid min-h-64 place-items-center text-muted">Нет записей в разделе «{label(kind)}».</div> : <div className="overflow-x-auto"><table className="w-full min-w-[800px] text-left text-[12px]"><thead className="border-b border-line bg-subtle text-muted"><tr><th className="px-4 py-3">Дата</th><th className="px-4 py-3">Название</th><th className="px-4 py-3">Клиент</th><th className="px-4 py-3 text-right">Сумма</th><th className="px-4 py-3">Статус</th><th className="px-4 py-3">Источник</th><th /></tr></thead><tbody>{items.map((record) => <tr key={record.id} className="border-b border-line last:border-0 hover:bg-subtle"><td className="px-4 py-3 text-muted">{day(record.occurred_on)}</td><td className="max-w-72 px-4 py-3"><b className="line-clamp-1">{record.name}</b>{record.note && <span className="line-clamp-1 text-muted">{record.note}</span>}</td><td className="px-4 py-3 text-muted">{record.customer_name ?? record.customer_external_id ?? "—"}</td><td className="px-4 py-3 text-right font-semibold">{money(record.amount)}</td><td className="px-4 py-3"><Pill tone={record.status === "CONFIRMED" ? "success" : "warn"}>{record.status === "CONFIRMED" ? "Проведён" : record.status}</Pill></td><td className="px-4 py-3"><Pill tone={record.source === "IFLOW" ? "info" : "quiet"}>{record.source === "IFLOW" ? "IFlowCRM" : "AlfaCRM"}</Pill></td><td className="px-4 py-3"><button onClick={() => setEdit(record)} className="p-1.5 text-muted hover:text-fg"><Pencil size={15} /></button><button onClick={() => void remove(record)} className="p-1.5 text-muted hover:text-danger"><Trash2 size={15} /></button></td></tr>)}</tbody></table></div>}</Panel>
    {edit && <FinanceEditor kind={kind} record={edit === "new" ? undefined : edit} branchId={selectedBranchId} onClose={() => setEdit(null)} onSaved={async () => { setEdit(null); await load(); }} />}
  </div>;
}

function FinanceEditor({ kind, record, branchId, onClose, onSaved }: { kind: FinanceKind; record?: FinanceRecord; branchId: string; onClose: () => void; onSaved: () => Promise<void> }) {
  const [name, setName] = useState(record?.name ?? ""); const [amount, setAmount] = useState(record?.amount ?? ""); const [date, setDate] = useState(record?.occurred_on ?? new Date().toISOString().slice(0, 10)); const [customer, setCustomer] = useState(record?.customer_name ?? ""); const [note, setNote] = useState(record?.note ?? ""); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const submit = async (event: React.FormEvent) => { event.preventDefault(); setBusy(true); try { const value = amount.trim() ? Number(amount.replace(",", ".")) : null; if (value !== null && !Number.isFinite(value)) throw new Error("Некорректная сумма"); const body = { kind, name, branch_external_id: branchId || null, occurred_on: kind === "PAYMENT" ? date : null, amount: value, customer_name: customer || null, status: record?.status ?? "CONFIRMED", note: note || null, payload: record?.payload ?? {} }; await api<FinanceRecord>(record ? `/finance/records/${record.id}` : "/finance/records", { method: record ? "PUT" : "POST", body: JSON.stringify(body) }); await onSaved(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось сохранить."); } finally { setBusy(false); } };
  return <form onSubmit={submit} className="contents"><Sheet title={record ? "Редактировать запись" : `Добавить: ${label(kind)}`} subtitle="Изменения сохраняются только в IFlowCRM." onClose={onClose} footer={<><Button onClick={onClose}>Отмена</Button><Button type="submit" variant="primary" busy={busy}>Сохранить</Button></>}><div className="space-y-4"><Field label="Название *"><input required value={name} onChange={(event) => setName(event.target.value)} className={FIELD} /></Field><div className="grid gap-3 sm:grid-cols-2"><Field label="Сумма, ₸"><input value={amount} onChange={(event) => setAmount(event.target.value)} inputMode="decimal" className={FIELD} /></Field><Field label="Дата"><input type="date" value={date} onChange={(event) => setDate(event.target.value)} className={FIELD} /></Field></div>{kind === "PAYMENT" && <Field label="Клиент / плательщик"><input value={customer} onChange={(event) => setCustomer(event.target.value)} className={FIELD} /></Field>}<Field label="Комментарий"><textarea value={note} onChange={(event) => setNote(event.target.value)} rows={3} className={FIELD} /></Field>{error && <p className="text-danger">{error}</p>}</div></Sheet></form>;
}
