"use client";

import { ChevronDown, Database, Loader2, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useOrganizationBranch } from "@/components/layout/branch-context";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { EducationRecord } from "@/lib/contracts";

export type ResourceKind = { key: string; label: string };
export type ResourceColumn = { key: string; label: string };
export type ResourceField = { key: string; label: string; type?: "text" | "textarea" | "datetime-local" | "number"; defaultValue?: string };
const FIELD = "w-full rounded-xl border border-line bg-panel px-3 py-2 text-[13px] outline-none focus:border-line-strong";

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.map((item) => typeof item === "object" ? JSON.stringify(item) : String(item)).join(", ") || "—";
  if (typeof value === "object") return Object.entries(value as Record<string, unknown>).map(([key, item]) => `${key}: ${display(item)}`).join(" · ");
  if (value === true || value === 1) return "Да";
  if (value === false || value === 0) return "Нет";
  return String(value);
}

function inputValue(value: unknown, type: ResourceField["type"]): string {
  const raw = value === null || value === undefined ? "" : String(value);
  return type === "datetime-local" ? raw.replace(" ", "T").slice(0, 16) : raw;
}

function outputValue(value: string, type: ResourceField["type"]): unknown {
  if (type === "number") return value === "" ? null : Number(value);
  if (type === "datetime-local") return value ? `${value.replace("T", " ")}:00` : "";
  return value;
}

export function ResourceWorkspace({ kinds, columns, emptyText, editable = false, fieldsByKind = {} }: {
  kinds: ResourceKind[];
  columns: ResourceColumn[];
  emptyText: string;
  editable?: boolean;
  fieldsByKind?: Record<string, ResourceField[]>;
}) {
  const { branches, selectedBranchId } = useOrganizationBranch();
  const [kind, setKind] = useState(kinds[0].key);
  const [rows, setRows] = useState<EducationRecord[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<EducationRecord | "new" | null>(null);
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [saving, setSaving] = useState(false);
  const fields = useMemo(() => fieldsByKind[kind] ?? [], [fieldsByKind, kind]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const branch = selectedBranchId ? `&branch_id=${encodeURIComponent(selectedBranchId)}` : "";
      setRows(await api<EducationRecord[]>(`/education/resources/${kind}?query=${encodeURIComponent(query)}${branch}`));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить данные.");
    } finally { setLoading(false); }
  }, [kind, query, selectedBranchId]);

  useEffect(() => { const timer = window.setTimeout(() => void load(), 150); return () => window.clearTimeout(timer); }, [load]);

  function openNew() {
    setDraft(Object.fromEntries(fields.map((field) => [field.key, field.defaultValue ?? ""])));
    setEditing("new");
  }

  function openEdit(row: EducationRecord) { setDraft({ ...row.data }); setEditing(row); }

  async function save() {
    if (!editing) return;
    const branchId = editing === "new" ? selectedBranchId || branches[0]?.id : editing.branch_external_id;
    if (!branchId) { setError("Сначала выберите филиал."); return; }
    setSaving(true);
    try {
      const normalized = { ...draft };
      for (const field of fields) normalized[field.key] = outputValue(inputValue(draft[field.key], field.type), field.type);
      if (editing === "new") {
        await api(`/education/resources/${kind}`, { method: "POST", body: JSON.stringify({ branch_external_id: branchId, data: normalized }) });
      } else {
        await api(`/education/resources/${kind}/${editing.id}`, { method: "PUT", body: JSON.stringify({ data: normalized }) });
      }
      setEditing(null);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить запись.");
    } finally { setSaving(false); }
  }

  async function remove(row: EducationRecord) {
    if (!window.confirm("Удалить эту запись? Она больше не появится после повторного импорта.")) return;
    try { await api(`/education/resources/${kind}/${row.id}`, { method: "DELETE" }); await load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось удалить запись."); }
  }

  return <div className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap gap-2">{kinds.map((item) => <button key={item.key} onClick={() => setKind(item.key)} className={`rounded-xl border px-3.5 py-2 text-[12px] font-semibold ${kind === item.key ? "border-selected-border bg-selected text-heading" : "border-line text-muted hover:bg-subtle"}`}>{item.label}</button>)}</div>
      <div className="flex items-center gap-2">{editable && <button onClick={openNew} className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-accent px-3.5 text-[12px] font-bold text-white"><Plus size={15} />Добавить</button>}<label className="relative"><Search size={15} className="absolute left-3 top-2.5 text-faint" /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Поиск…" className="h-9 w-64 rounded-xl border border-line bg-panel pl-9 pr-3 text-[12px] outline-none focus:border-line-strong" /></label></div>
    </div>
    {error && <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}
    <Panel className="overflow-hidden">{loading ? <div className="flex min-h-48 items-center justify-center gap-2 text-[13px] text-muted"><Loader2 className="animate-spin" size={17} />Загрузка…</div> : rows.length === 0 ? <div className="flex min-h-48 flex-col items-center justify-center px-6 text-center"><Database size={28} className="text-faint" /><b className="mt-3 text-[13px] text-heading">{emptyText}</b><p className="mt-1 text-[12px] text-muted">Подключите импорт в «Настройки → Интеграции» или добавьте запись вручную.</p></div> : <div className="overflow-x-auto"><table className="w-full min-w-[980px] text-left text-[12px]"><thead className="border-b border-line bg-subtle text-muted"><tr><th className="px-4 py-3 font-semibold">ID</th>{columns.map((column) => <th key={column.key} className="px-4 py-3 font-semibold">{column.label}</th>)}<th className="px-4 py-3 font-semibold">Филиал</th><th className="px-4 py-3 font-semibold">Исходная запись</th>{editable && <th className="w-24 px-4 py-3" />}</tr></thead><tbody>{rows.map((row) => <tr key={row.id} className="border-b border-line last:border-0 hover:bg-subtle"><td className="px-4 py-3 text-faint">{row.external_id}</td>{columns.map((column) => <td key={column.key} className="max-w-[340px] px-4 py-3 text-fg"><span className="line-clamp-3">{display(row.display?.[column.key] ?? row.data[column.key])}</span></td>)}<td className="px-4 py-3 text-muted">{display(row.display?.branch ?? row.branch_external_id)}</td><td className="px-4 py-3 align-top"><details className="group min-w-44"><summary className="flex cursor-pointer list-none items-center gap-1.5 font-semibold text-accent"><ChevronDown size={14} className="transition-transform group-open:rotate-180" />Все поля</summary><pre className="mt-2 max-h-72 max-w-xl overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-panel p-3 text-[11px] leading-relaxed text-muted">{JSON.stringify(row.data, null, 2)}</pre></details></td>{editable && <td className="px-4 py-3"><div className="flex gap-1"><button onClick={() => openEdit(row)} title="Редактировать" className="rounded-lg p-2 text-muted hover:bg-subtle hover:text-heading"><Pencil size={15} /></button><button onClick={() => void remove(row)} title="Удалить" className="rounded-lg p-2 text-danger hover:bg-danger-soft"><Trash2 size={15} /></button></div></td>}</tr>)}</tbody></table></div>}</Panel>
    {editing && <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/55 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget) setEditing(null); }}><Panel className="max-h-[88vh] w-full max-w-2xl overflow-y-auto p-5"><div className="mb-5 flex items-center justify-between"><div><h2 className="text-lg font-bold text-heading">{editing === "new" ? "Добавить запись" : "Редактировать запись"}</h2><p className="mt-1 text-[12px] text-muted">Структура сохраняется в том же формате AlfaCRM.</p></div><button onClick={() => setEditing(null)} className="rounded-lg p-2 text-muted hover:bg-subtle"><X size={18} /></button></div><div className="grid gap-4 sm:grid-cols-2">{fields.map((field) => <label key={field.key} className={field.type === "textarea" ? "sm:col-span-2" : ""}><span className="mb-1.5 block text-[12px] font-semibold text-muted">{field.label}</span>{field.type === "textarea" ? <textarea rows={4} value={inputValue(draft[field.key], field.type)} onChange={(event) => setDraft((current) => ({ ...current, [field.key]: event.target.value }))} className={FIELD} /> : <input type={field.type ?? "text"} value={inputValue(draft[field.key], field.type)} onChange={(event) => setDraft((current) => ({ ...current, [field.key]: event.target.value }))} className={FIELD} />}</label>)}</div><div className="mt-6 flex justify-end gap-2"><button onClick={() => setEditing(null)} className="rounded-xl border border-line px-4 py-2 text-[12px] font-semibold text-muted">Отмена</button><button disabled={saving} onClick={() => void save()} className="rounded-xl bg-accent px-5 py-2 text-[12px] font-bold text-white disabled:opacity-50">{saving ? "Сохраняем…" : "Сохранить"}</button></div></Panel></div>}
  </div>;
}
