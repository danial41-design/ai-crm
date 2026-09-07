"use client";

import { CalendarDays, ChevronLeft, ChevronRight, Clock3, Loader2, MapPin, Plus, Trash2, Users } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { Lesson } from "@/lib/contracts";

const FIELD = "w-full rounded-xl border border-line bg-subtle px-3 py-2.5 text-[13px] text-fg outline-none focus:border-line-strong";
const STATUS: Record<string, string> = { PLANNED: "Запланирован", DONE: "Проведён", CANCELED: "Отменён" };

function iso(day: Date) {
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}
function monday(value: Date) {
  const day = new Date(value);
  day.setHours(0, 0, 0, 0);
  day.setDate(day.getDate() - ((day.getDay() + 6) % 7));
  return day;
}
function plusDays(value: Date, amount: number) {
  const day = new Date(value);
  day.setDate(day.getDate() + amount);
  return day;
}

export function LessonsWorkspace() {
  const [week, setWeek] = useState(() => monday(new Date()));
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const days = useMemo(() => Array.from({ length: 7 }, (_, index) => plusDays(week, index)), [week]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setLessons(await api<Lesson[]>(`/lessons?date_from=${iso(week)}&date_to=${iso(plusDays(week, 6))}`));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить расписание.");
    } finally {
      setLoading(false);
    }
  }, [week]);

  useEffect(() => {
    void (async () => {
      await load();
    })();
  }, [load]);

  async function remove(item: Lesson) {
    if (!confirm(`Удалить урок «${item.name}»?`)) return;
    await api(`/lessons/${item.id}`, { method: "DELETE" });
    await load();
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button onClick={() => setWeek(plusDays(week, -7))} className="grid h-9 w-9 place-items-center rounded-xl border border-line hover:bg-selected"><ChevronLeft size={17} /></button>
          <button onClick={() => setWeek(monday(new Date()))} className="h-9 rounded-xl border border-line px-4 text-[12px] font-semibold hover:bg-selected">Сегодня</button>
          <button onClick={() => setWeek(plusDays(week, 7))} className="grid h-9 w-9 place-items-center rounded-xl border border-line hover:bg-selected"><ChevronRight size={17} /></button>
          <span className="ml-2 text-[13px] font-semibold text-heading">{week.toLocaleDateString("ru-RU", { day: "numeric", month: "long" })} — {plusDays(week, 6).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" })}</span>
        </div>
        <button onClick={() => setCreating(true)} className="inline-flex h-10 items-center gap-2 rounded-xl bg-accent px-4 text-[13px] font-bold text-white"><Plus size={17} />Добавить урок</button>
      </div>

      {error && <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">{error}</p>}
      {loading ? (
        <Panel className="flex min-h-60 items-center justify-center gap-2 text-muted"><Loader2 className="animate-spin" size={18} />Загружаем расписание…</Panel>
      ) : (
        <div className="grid gap-3 xl:grid-cols-7">
          {days.map((day) => {
            const current = lessons.filter((item) => item.lesson_date === iso(day));
            const today = iso(day) === iso(new Date());
            return (
              <Panel key={iso(day)} className={`min-h-52 overflow-hidden ${today ? "border-accent-border" : ""}`}>
                <div className="border-b border-line px-3 py-2.5">
                  <p className="text-[11px] font-semibold uppercase text-muted">{day.toLocaleDateString("ru-RU", { weekday: "short" })}</p>
                  <p className={`text-[18px] font-bold ${today ? "text-accent" : "text-heading"}`}>{day.getDate()}</p>
                </div>
                <div className="space-y-2 p-2">
                  {current.length === 0 && <p className="px-1 py-5 text-center text-[11px] text-faint">Нет уроков</p>}
                  {current.map((item) => (
                    <div key={item.id} className="group rounded-xl border border-line bg-subtle p-2.5">
                      <div className="flex items-start justify-between gap-1">
                        <b className="text-[12px] leading-snug text-heading">{item.name}</b>
                        <button onClick={() => void remove(item)} className="text-faint opacity-0 hover:text-danger group-hover:opacity-100" aria-label="Удалить"><Trash2 size={13} /></button>
                      </div>
                      <p className="mt-1 flex items-center gap-1 text-[11px] text-muted"><Clock3 size={11} />{item.time_from}–{item.time_to}</p>
                      {item.teacher_names.length > 0 && <p className="mt-1 truncate text-[11px] text-muted">{item.teacher_names.join(", ")}</p>}
                      {item.group_names.length > 0 && <p className="mt-1 flex items-center gap-1 truncate text-[11px] text-muted"><Users size={11} />{item.group_names.join(", ")}</p>}
                      {item.room_name && <p className="mt-1 flex items-center gap-1 truncate text-[11px] text-muted"><MapPin size={11} />{item.room_name}</p>}
                      <span className="mt-2 inline-flex rounded-full border border-line px-2 py-0.5 text-[10px] text-muted">{STATUS[item.status] ?? item.status}</span>
                    </div>
                  ))}
                </div>
              </Panel>
            );
          })}
        </div>
      )}
      {creating && <LessonModal initialDate={iso(new Date())} onClose={() => setCreating(false)} onCreated={async () => { setCreating(false); setWeek(monday(new Date())); await load(); }} />}
    </div>
  );
}

function LessonModal({ initialDate, onClose, onCreated }: { initialDate: string; onClose: () => void; onCreated: () => Promise<void> }) {
  const [form, setForm] = useState({ name: "", lesson_date: initialDate, time_from: "09:00", time_to: "10:00", subject_name: "", teacher_names: "", group_names: "", room_name: "", note: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setBusy(true); setError("");
    try {
      await api("/lessons", { method: "POST", body: JSON.stringify({ ...form, teacher_names: form.teacher_names.split(",").map(v => v.trim()).filter(Boolean), group_names: form.group_names.split(",").map(v => v.trim()).filter(Boolean), customer_names: [], topic: null, status: "PLANNED" }) });
      await onCreated();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось создать урок."); }
    finally { setBusy(false); }
  }
  return (
    <div className="fixed inset-0 z-[80] grid place-items-center bg-black/60 p-4 backdrop-blur-sm" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <Panel className="w-full max-w-xl p-5">
        <div className="mb-4 flex items-center gap-3"><span className="grid h-10 w-10 place-items-center rounded-xl bg-accent-soft text-accent"><CalendarDays size={20} /></span><div><h2 className="font-bold text-heading">Новый урок</h2><p className="text-[12px] text-muted">Добавьте занятие в общее расписание</p></div></div>
        {error && <p className="mb-3 rounded-xl bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="sm:col-span-2 text-[12px] text-muted">Название<input className={`${FIELD} mt-1`} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></label>
          <label className="text-[12px] text-muted">Дата<input type="date" className={`${FIELD} mt-1`} value={form.lesson_date} onChange={e => setForm({ ...form, lesson_date: e.target.value })} /></label>
          <div className="grid grid-cols-2 gap-2"><label className="text-[12px] text-muted">С<input type="time" className={`${FIELD} mt-1`} value={form.time_from} onChange={e => setForm({ ...form, time_from: e.target.value })} /></label><label className="text-[12px] text-muted">До<input type="time" className={`${FIELD} mt-1`} value={form.time_to} onChange={e => setForm({ ...form, time_to: e.target.value })} /></label></div>
          <label className="text-[12px] text-muted">Предмет<input className={`${FIELD} mt-1`} value={form.subject_name} onChange={e => setForm({ ...form, subject_name: e.target.value })} /></label>
          <label className="text-[12px] text-muted">Аудитория<input className={`${FIELD} mt-1`} value={form.room_name} onChange={e => setForm({ ...form, room_name: e.target.value })} /></label>
          <label className="text-[12px] text-muted">Педагоги через запятую<input className={`${FIELD} mt-1`} value={form.teacher_names} onChange={e => setForm({ ...form, teacher_names: e.target.value })} /></label>
          <label className="text-[12px] text-muted">Группы через запятую<input className={`${FIELD} mt-1`} value={form.group_names} onChange={e => setForm({ ...form, group_names: e.target.value })} /></label>
          <label className="sm:col-span-2 text-[12px] text-muted">Комментарий<textarea className={`${FIELD} mt-1 min-h-20`} value={form.note} onChange={e => setForm({ ...form, note: e.target.value })} /></label>
        </div>
        <div className="mt-5 flex justify-end gap-2"><button onClick={onClose} className="rounded-xl border border-line px-4 py-2 text-[13px] font-semibold">Отмена</button><button disabled={busy || !form.name} onClick={() => void save()} className="inline-flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-[13px] font-bold text-white disabled:opacity-50">{busy && <Loader2 size={14} className="animate-spin" />}Создать</button></div>
      </Panel>
    </div>
  );
}
