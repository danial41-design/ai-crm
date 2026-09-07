"use client";

import { ChevronDown, Database, Loader2, Search } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { EducationRecord } from "@/lib/contracts";

export type ResourceKind = { key: string; label: string };
export type ResourceColumn = { key: string; label: string };

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.map((item) => typeof item === "object" ? JSON.stringify(item) : String(item)).join(", ") || "—";
  if (typeof value === "object") return Object.entries(value as Record<string, unknown>).map(([key, item]) => `${key}: ${display(item)}`).join(" · ");
  if (value === true || value === 1) return "Да";
  if (value === false || value === 0) return "Нет";
  return String(value);
}

export function ResourceWorkspace({ kinds, columns, emptyText }: { kinds: ResourceKind[]; columns: ResourceColumn[]; emptyText: string }) {
  const [kind, setKind] = useState(kinds[0].key);
  const [rows, setRows] = useState<EducationRecord[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setLoading(true);
    try {
      setRows(await api<EducationRecord[]>(`/education/resources/${kind}?query=${encodeURIComponent(query)}`));
      setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось загрузить данные."); }
    finally { setLoading(false); }
  }, [kind, query]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 150); return () => window.clearTimeout(timer); }, [load]);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">{kinds.map((item) => <button key={item.key} onClick={() => setKind(item.key)} className={`rounded-xl border px-3.5 py-2 text-[12px] font-semibold ${kind === item.key ? "border-selected-border bg-selected text-heading" : "border-line text-muted hover:bg-subtle"}`}>{item.label}</button>)}</div>
        <label className="relative"><Search size={15} className="absolute left-3 top-2.5 text-faint" /><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Поиск…" className="h-9 w-64 rounded-xl border border-line bg-panel pl-9 pr-3 text-[12px] outline-none focus:border-line-strong" /></label>
      </div>
      {error && <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}
      <Panel className="overflow-hidden">
        {loading ? <div className="flex min-h-48 items-center justify-center gap-2 text-[13px] text-muted"><Loader2 className="animate-spin" size={17} />Загрузка…</div> : rows.length === 0 ? <div className="flex min-h-48 flex-col items-center justify-center px-6 text-center"><Database size={28} className="text-faint" /><b className="mt-3 text-[13px] text-heading">{emptyText}</b><p className="mt-1 text-[12px] text-muted">Подключите импорт в «Настройки → Интеграции» или дождитесь следующей синхронизации.</p></div> : <div className="overflow-x-auto"><table className="w-full min-w-[860px] text-left text-[12px]"><thead className="border-b border-line bg-subtle text-muted"><tr><th className="px-4 py-3 font-semibold">ID</th>{columns.map((column) => <th key={column.key} className="px-4 py-3 font-semibold">{column.label}</th>)}<th className="px-4 py-3 font-semibold">Филиал</th><th className="px-4 py-3 font-semibold">Исходная запись</th></tr></thead><tbody>{rows.map((row) => <tr key={row.id} className="border-b border-line last:border-0 hover:bg-subtle"><td className="px-4 py-3 text-faint">{row.external_id}</td>{columns.map((column) => <td key={column.key} className="max-w-[340px] px-4 py-3 text-fg"><span className="line-clamp-3">{display(row.data[column.key])}</span></td>)}<td className="px-4 py-3 text-muted">{row.branch_external_id || "—"}</td><td className="px-4 py-3 align-top"><details className="group min-w-44"><summary className="flex cursor-pointer list-none items-center gap-1.5 font-semibold text-accent"><ChevronDown size={14} className="transition-transform group-open:rotate-180" />Все поля</summary><pre className="mt-2 max-h-72 max-w-xl overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-panel p-3 text-[11px] leading-relaxed text-muted">{JSON.stringify(row.data, null, 2)}</pre></details></td></tr>)}</tbody></table></div>}
      </Panel>
    </div>
  );
}
