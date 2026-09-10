"use client";

import { CalendarClock, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useOrganizationBranch } from "@/components/layout/branch-context";
import { Button, FIELD, Field, Pill } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { PassKind, PassPage, PassRecord, PassSummary } from "@/lib/contracts";

const TABS: Array<[PassKind, string]> = [
  ["SUBSCRIPTION", "Абонементы клиентов"],
  ["TARIFF", "Тарифы"],
];
const money = (value: string | null) => value === null ? "—" : `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Number(value))} ₸`;
const day = (value: string | null) => value ? new Intl.DateTimeFormat("ru-RU").format(new Date(`${value}T00:00:00`)) : "—";

export function PassesWorkspace() {
  const { selectedBranchId } = useOrganizationBranch();
  const [kind, setKind] = useState<PassKind>("SUBSCRIPTION");
  const [items, setItems] = useState<PassRecord[]>([]);
  const [summary, setSummary] = useState<PassSummary | null>(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editor, setEditor] = useState<PassRecord | "new" | null>(null);
  const [adjust, setAdjust] = useState<PassRecord | null>(null);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ kind, page_size: "100" });
      if (selectedBranchId) params.set("branch_id", selectedBranchId);
      if (query.trim()) params.set("query", query.trim());
      const suffix = selectedBranchId ? `?branch_id=${encodeURIComponent(selectedBranchId)}` : "";
      const [page, totals] = await Promise.all([api<PassPage>(`/passes/records?${params}`), api<PassSummary>(`/passes/summary${suffix}`)]);
      setItems(page.items); setSummary(totals); setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось загрузить абонементы."); }
    finally { setLoading(false); }
  }, [kind, query, selectedBranchId]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 150); return () => window.clearTimeout(timer); }, [load]);
  const remove = async (record: PassRecord) => {
    if (!window.confirm(`Удалить «${record.name}» только из IFlowCRM?`)) return;
    try { await api<unknown>(`/passes/records/${record.id}`, { method: "DELETE" }); await load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось удалить запись."); }
  };
  return <div className="space-y-4">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[["Активные", summary?.active, "text-accent"], ["Заканчиваются за 7 дней", summary?.expiring, "text-warning"], ["Истекли", summary?.expired, "text-danger"], ["Всего", summary?.total, "text-heading"]].map(([title, value, tone]) => <Panel key={title} className="p-4"><span className="text-[12px] text-muted">{title}</span><b className={`mt-1 block text-[22px] ${tone}`}>{value ?? 0}</b></Panel>)}</div>
    <div className="flex flex-wrap items-center justify-between gap-3"><div className="flex gap-2">{TABS.map(([key, name]) => <button key={key} type="button" onClick={() => setKind(key)} className={`rounded-xl border px-3 py-2 text-[12px] font-semibold ${kind === key ? "border-selected-border bg-selected text-heading" : "border-line text-muted hover:bg-subtle"}`}>{name}</button>)}</div><Button variant="primary" onClick={() => setEditor("new")}><Plus size={16} />{kind === "TARIFF" ? "Добавить тариф" : "Добавить абонемент"}</Button></div>
    <Panel className="overflow-hidden"><div className="border-b border-line p-3"><label className="relative block max-w-md"><Search size={15} className="absolute left-3 top-2.5 text-faint" /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Поиск по названию, клиенту или комментарию" className={`${FIELD} h-9 pl-9`} /></label></div>{error && <p className="m-3 rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}{loading ? <div className="grid min-h-64 place-items-center text-muted">Загрузка…</div> : items.length === 0 ? <div className="grid min-h-64 place-items-center text-muted">Нет записей в этом разделе.</div> : <div className="overflow-x-auto"><table className="w-full min-w-[900px] text-left text-[12px]"><thead className="border-b border-line bg-subtle text-muted"><tr><th className="px-4 py-3">Название</th><th className="px-4 py-3">Клиент</th><th className="px-4 py-3">Период</th><th className="px-4 py-3">Уроки</th><th className="px-4 py-3 text-right">Стоимость / баланс</th><th className="px-4 py-3">Статус</th><th className="px-4 py-3">Источник</th><th /></tr></thead><tbody>{items.map((record) => <tr key={record.id} className="border-b border-line last:border-0 hover:bg-subtle"><td className="max-w-60 px-4 py-3"><b className="line-clamp-1">{record.name}</b>{record.note && <span className="line-clamp-1 text-muted">{record.note}</span>}</td><td className="px-4 py-3 text-muted">{record.customer_name ?? record.customer_external_id ?? "—"}</td><td className="px-4 py-3 text-muted">{day(record.start_date)} — {day(record.end_date)}</td><td className="px-4 py-3">{record.lesson_limit === null ? "—" : `${record.lessons_used} / ${record.lesson_limit}`}</td><td className="px-4 py-3 text-right"><b>{money(record.price)}</b>{record.balance !== null && <span className="block text-muted">Баланс: {money(record.balance)}</span>}</td><td className="px-4 py-3"><Pill tone={record.status === "ACTIVE" ? "success" : record.status === "ARCHIVED" ? "quiet" : "warn"}>{record.status === "ACTIVE" ? "Активен" : record.status}</Pill></td><td className="px-4 py-3"><Pill tone={record.source === "IFLOW" ? "info" : "quiet"}>{record.source === "IFLOW" ? "IFlowCRM" : "AlfaCRM"}</Pill></td><td className="whitespace-nowrap px-4 py-3">{record.kind === "SUBSCRIPTION" && <button title="Продлить, пополнить или списать урок" onClick={() => setAdjust(record)} className="p-1.5 text-muted hover:text-accent"><CalendarClock size={15} /></button>}<button title="Редактировать" onClick={() => setEditor(record)} className="p-1.5 text-muted hover:text-fg"><Pencil size={15} /></button><button title="Удалить" onClick={() => void remove(record)} className="p-1.5 text-muted hover:text-danger"><Trash2 size={15} /></button></td></tr>)}</tbody></table></div>}</Panel>
    {editor && <PassEditor kind={kind} record={editor === "new" ? undefined : editor} branchId={selectedBranchId} onClose={() => setEditor(null)} onSaved={async () => { setEditor(null); await load(); }} />}
    {adjust && <PassAdjustmentDialog record={adjust} onClose={() => setAdjust(null)} onSaved={async () => { setAdjust(null); await load(); }} />}
  </div>;
}

function PassEditor({ kind, record, branchId, onClose, onSaved }: { kind: PassKind; record?: PassRecord; branchId: string; onClose: () => void; onSaved: () => Promise<void> }) {
  const [name, setName] = useState(record?.name ?? ""); const [customer, setCustomer] = useState(record?.customer_name ?? ""); const [price, setPrice] = useState(record?.price ?? ""); const [limit, setLimit] = useState(record?.lesson_limit?.toString() ?? ""); const [start, setStart] = useState(record?.start_date ?? new Date().toISOString().slice(0, 10)); const [end, setEnd] = useState(record?.end_date ?? ""); const [status, setStatus] = useState(record?.status ?? "ACTIVE"); const [note, setNote] = useState(record?.note ?? ""); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const submit = async (event: React.FormEvent) => { event.preventDefault(); setBusy(true); try { const value = price.trim() ? Number(price.replace(",", ".")) : null; const lessons = limit.trim() ? Number(limit) : null; if ((value !== null && !Number.isFinite(value)) || (lessons !== null && (!Number.isInteger(lessons) || lessons < 0))) throw new Error("Проверьте стоимость и количество уроков."); const body = { kind, name, branch_external_id: branchId || null, customer_name: customer || null, start_date: start || null, end_date: end || null, price: value, lesson_limit: lessons, lessons_used: record?.lessons_used ?? 0, balance: record?.balance ?? null, status, note: note || null, payload: record?.payload ?? {} }; await api<PassRecord>(record ? `/passes/records/${record.id}` : "/passes/records", { method: record ? "PUT" : "POST", body: JSON.stringify(body) }); await onSaved(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось сохранить."); } finally { setBusy(false); } };
  return <form onSubmit={submit} className="contents"><Sheet title={record ? "Редактировать" : kind === "TARIFF" ? "Новый тариф" : "Новый абонемент"} subtitle="Изменения сохраняются в IFlowCRM; импорт AlfaCRM не перезаписывает вручную изменённую запись." onClose={onClose} footer={<><Button onClick={onClose}>Отмена</Button><Button type="submit" variant="primary" busy={busy}>Сохранить</Button></>}><div className="space-y-4"><Field label="Название *"><input required value={name} onChange={(event) => setName(event.target.value)} className={FIELD} /></Field>{kind === "SUBSCRIPTION" && <Field label="Клиент"><input value={customer} onChange={(event) => setCustomer(event.target.value)} className={FIELD} /></Field>}<div className="grid gap-3 sm:grid-cols-2"><Field label="Стоимость, ₸"><input value={price} onChange={(event) => setPrice(event.target.value)} inputMode="decimal" className={FIELD} /></Field><Field label="Лимит уроков"><input value={limit} onChange={(event) => setLimit(event.target.value)} inputMode="numeric" className={FIELD} /></Field><Field label="Начало"><input type="date" value={start} onChange={(event) => setStart(event.target.value)} className={FIELD} /></Field><Field label="Действует до"><input type="date" value={end} onChange={(event) => setEnd(event.target.value)} className={FIELD} /></Field></div><Field label="Статус"><select value={status} onChange={(event) => setStatus(event.target.value)} className={FIELD}><option value="ACTIVE">Активен</option><option value="PAUSED">Приостановлен</option><option value="ARCHIVED">Архив</option></select></Field><Field label="Комментарий"><textarea value={note} onChange={(event) => setNote(event.target.value)} rows={3} className={FIELD} /></Field>{error && <p className="text-danger">{error}</p>}</div></Sheet></form>;
}

function PassAdjustmentDialog({ record, onClose, onSaved }: { record: PassRecord; onClose: () => void; onSaved: () => Promise<void> }) {
  const [lessons, setLessons] = useState("0"); const [balance, setBalance] = useState(record.balance ?? ""); const [end, setEnd] = useState(record.end_date ?? ""); const [note, setNote] = useState(record.note ?? ""); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const submit = async (event: React.FormEvent) => { event.preventDefault(); setBusy(true); try { const lessonValue = Number(lessons); const balanceValue = balance.trim() ? Number(balance.replace(",", ".")) : null; if (!Number.isInteger(lessonValue) || !Number.isFinite(balanceValue ?? 0)) throw new Error("Проверьте значения."); await api<PassRecord>(`/passes/records/${record.id}/adjust`, { method: "POST", body: JSON.stringify({ lessons: lessonValue, balance: balanceValue, end_date: end || null, note: note || null }) }); await onSaved(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось обновить абонемент."); } finally { setBusy(false); } };
  return <form onSubmit={submit} className="contents"><Sheet title="Операция с абонементом" subtitle="Положительное число — списать уроки; отрицательное — вернуть. Можно продлить срок или изменить баланс." onClose={onClose} footer={<><Button onClick={onClose}>Отмена</Button><Button type="submit" variant="primary" busy={busy}>Применить</Button></>}><div className="space-y-4"><Field label="Списать / вернуть уроки"><input value={lessons} onChange={(event) => setLessons(event.target.value)} inputMode="numeric" className={FIELD} /></Field><Field label="Баланс, ₸"><input value={balance} onChange={(event) => setBalance(event.target.value)} inputMode="decimal" className={FIELD} /></Field><Field label="Действует до"><input type="date" value={end} onChange={(event) => setEnd(event.target.value)} className={FIELD} /></Field><Field label="Комментарий"><textarea value={note} onChange={(event) => setNote(event.target.value)} rows={3} className={FIELD} /></Field>{error && <p className="text-danger">{error}</p>}</div></Sheet></form>;
}
