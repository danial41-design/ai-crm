"use client";

import { Building2, Loader2, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";

type Company = { id: string; name: string; phone: string | null; email: string | null; website: string | null; custom_data: Record<string, unknown> };
const FIELD = "rounded-xl border border-line bg-subtle px-3 py-2 text-[12px] outline-none focus:border-line-strong";

export function CompaniesWorkspace() {
  const [rows, setRows] = useState<Company[]>([]);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", phone: "", email: "", website: "" });
  const [error, setError] = useState("");
  const load = useCallback(async () => { try { setRows(await api<Company[]>("/companies")); setError(""); } catch (reason) { setError(reason instanceof Error ? reason.message : "Ошибка загрузки"); } finally { setLoading(false); } }, []);
  useEffect(() => { void (async () => { await load(); })(); }, [load]);
  async function create() {
    try { await api("/companies", { method: "POST", body: JSON.stringify({ ...form, responsible_membership_id: null, custom_data: {} }) }); setForm({ name: "", phone: "", email: "", website: "" }); setOpen(false); await load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось создать организацию"); }
  }
  return <div className="space-y-4">
    <div className="flex justify-end"><button onClick={() => setOpen((value) => !value)} className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg"><Plus size={16} />Добавить юр. лицо</button></div>
    {error && <p className="rounded-xl bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}
    {open && <Panel className="grid gap-3 p-4 md:grid-cols-4"><input className={FIELD} placeholder="Название" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /><input className={FIELD} placeholder="Телефон" value={form.phone} onChange={e => setForm({ ...form, phone: e.target.value })} /><input className={FIELD} placeholder="E-mail" value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} /><input className={FIELD} placeholder="Сайт" value={form.website} onChange={e => setForm({ ...form, website: e.target.value })} /><button disabled={!form.name} onClick={() => void create()} className="rounded-xl bg-accent px-4 py-2 text-[12px] font-bold text-white disabled:opacity-50 md:col-start-4">Сохранить</button></Panel>}
    <Panel className="overflow-hidden">{loading ? <div className="flex min-h-48 items-center justify-center"><Loader2 className="animate-spin text-muted" /></div> : rows.length === 0 ? <div className="flex min-h-48 flex-col items-center justify-center text-muted"><Building2 size={30} /><p className="mt-2 text-[13px]">Юридических лиц пока нет</p></div> : <div className="divide-y divide-line">{rows.map(row => <div key={row.id} className="grid gap-2 px-4 py-3 text-[12px] md:grid-cols-[2fr_1fr_1fr_1fr]"><b className="text-heading">{row.name}</b><span>{row.phone || "—"}</span><span>{row.email || "—"}</span><span>{row.website || "—"}</span></div>)}</div>}</Panel>
  </div>;
}
