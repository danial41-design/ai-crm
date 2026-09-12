"use client";

import {
  CalendarDays,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  List,
  Loader2,
  Pencil,
  Plus,
  Search,
  Trash2,
  Users,
  UsersRound,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Panel } from "@/components/ui/panel";
import { useOrganizationBranch } from "@/components/layout/branch-context";
import { api } from "@/lib/api";
import type {
  EducationRecord,
  Lesson,
  Teacher,
  TeacherPage,
} from "@/lib/contracts";

const FIELD =
  "w-full rounded-xl border border-line bg-subtle px-3 py-2.5 text-[13px] text-fg outline-none focus:border-line-strong";
const STATUS: Record<string, string> = {
  PLANNED: "Запланирован",
  DONE: "Проведён",
  CANCELED: "Отменён",
};
const FALLBACK_LESSON_COLOR = "#217A43";
type View = "day" | "week" | "month";
const iso = (v: Date) =>
  `${v.getFullYear()}-${String(v.getMonth() + 1).padStart(2, "0")}-${String(v.getDate()).padStart(2, "0")}`;
const addDays = (v: Date, n: number) => {
  const d = new Date(v);
  d.setDate(d.getDate() + n);
  return d;
};
const monday = (v: Date) => addDays(v, -((v.getDay() + 6) % 7));
const names = (v: string[] | null | undefined) => (v ?? []).join(", ");
const fmt = (v: string, options: Intl.DateTimeFormatOptions) =>
  new Date(`${v}T12:00:00`).toLocaleDateString("ru-RU", options);
const duration = (from: string, to: string) => {
  const [fromHour, fromMinute] = from.split(":").map(Number);
  const [toHour, toMinute] = to.split(":").map(Number);
  const minutes = Math.max(
    0,
    toHour * 60 + toMinute - fromHour * 60 - fromMinute,
  );
  return `${minutes} мин`;
};

type LessonTeacher = { key: string; name: string; color: string };

function lessonTeacher(item: Lesson, teachers: Teacher[]): LessonTeacher {
  const byId = new Map(teachers.map((teacher) => [teacher.id, teacher]));
  const byName = new Map(
    teachers.map((teacher) => [teacher.full_name, teacher]),
  );
  const byExternalId = new Map(
    teachers
      .filter((teacher): teacher is Teacher & { external_id: string } =>
        Boolean(teacher.external_id),
      )
      .map((teacher) => [teacher.external_id, teacher]),
  );
  const teacher =
    (item.teacher_ids ?? []).map((id) => byId.get(id)).find(Boolean) ??
    (item.teacher_external_ids ?? [])
      .map((id) => byExternalId.get(id))
      .find(Boolean) ??
    item.teacher_names
      .map(
        (name) =>
          byName.get(name) ?? byExternalId.get(name.replace(/^#/, "").trim()),
      )
      .find(Boolean);
  if (teacher) {
    return {
      key: teacher.id,
      name: teacher.full_name,
      color: teacher.color || FALLBACK_LESSON_COLOR,
    };
  }
  const name = item.teacher_names[0] || "Без педагога";
  return { key: `name:${name}`, name, color: FALLBACK_LESSON_COLOR };
}

function lessonColor(item: Lesson, teachers: Teacher[]) {
  return lessonTeacher(item, teachers).color;
}

type Choice = { value: string; label: string; hint?: string };

function ChoicePicker({
  title,
  query,
  onQueryChange,
  options,
  selected,
  multiple = false,
  onChoose,
  onClose,
}: {
  title: string;
  query: string;
  onQueryChange: (value: string) => void;
  options: Choice[];
  selected: string[];
  multiple?: boolean;
  onChoose: (option: Choice) => void;
  onClose: () => void;
}) {
  const matches = options
    .filter((option) =>
      option.label.toLocaleLowerCase().includes(query.toLocaleLowerCase()),
    )
    .slice(0, 50);

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex items-end justify-center bg-black/40 p-3 sm:items-center"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="w-full max-w-md rounded-2xl border border-line bg-surface p-4 shadow-2xl"
      >
        <div className="mb-3 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-heading">{title}</h3>
          <button
            type="button"
            aria-label="Закрыть"
            onClick={onClose}
            className="grid h-8 w-8 place-items-center rounded-lg text-lg text-muted hover:bg-subtle hover:text-fg"
          >
            ×
          </button>
        </div>
        <label className="relative block">
          <Search size={14} className="absolute left-3 top-3 text-faint" />
          <input
            autoFocus
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder="Поиск…"
            className={`${FIELD} h-10 pl-9`}
          />
        </label>
        <div className="mt-2 max-h-72 overflow-y-auto pr-1">
          {!matches.length ? (
            <p className="px-2 py-4 text-[12px] text-muted">
              Ничего не найдено
            </p>
          ) : (
            matches.map((option) => {
              const checked = selected.includes(option.label);
              return (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => onChoose(option)}
                  className={`flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left text-[13px] hover:bg-selected ${checked ? "bg-selected text-heading" : "text-fg"}`}
                >
                  {multiple && (
                    <span
                      className={`grid h-4 w-4 shrink-0 place-items-center rounded border text-[10px] ${checked ? "border-accent bg-accent text-white" : "border-line"}`}
                    >
                      {checked ? "✓" : ""}
                    </span>
                  )}
                  <span className="min-w-0">
                    <b className="block font-medium">{option.label}</b>
                    {option.hint && (
                      <span className="text-[11px] text-muted">
                        {option.hint}
                      </span>
                    )}
                  </span>
                </button>
              );
            })
          )}
        </div>
        {multiple && (
          <div className="mt-3 flex justify-end">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl bg-accent px-4 py-2 text-[12px] font-semibold text-white"
            >
              Готово
            </button>
          </div>
        )}
      </section>
    </div>,
    document.body,
  );
}

function SearchSelect({
  label,
  value,
  options,
  placeholder,
  onChange,
}: {
  label: string;
  value: string;
  options: Choice[];
  placeholder: string;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  return (
    <div className="block text-[12px] text-muted">
      <span>{label}</span>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`${FIELD} mt-1 flex min-h-10 items-center justify-between text-left ${open ? "border-line-strong" : ""}`}
      >
        <span className={value ? "text-fg" : "text-faint"}>
          {value || placeholder}
        </span>
        <ChevronDown size={15} className="text-faint" />
      </button>
      {open && (
        <ChoicePicker
          title={label}
          query={query}
          onQueryChange={setQuery}
          options={options}
          selected={value ? [value] : []}
          onChoose={(option) => {
            onChange(option.label);
            setQuery("");
            setOpen(false);
          }}
          onClose={() => {
            setQuery("");
            setOpen(false);
          }}
        />
      )}
    </div>
  );
}

function MultiSearchSelect({
  label,
  value,
  options,
  placeholder,
  onChange,
}: {
  label: string;
  value: string;
  options: Choice[];
  placeholder: string;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const selected = value
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);
  const toggle = (name: string) =>
    onChange(
      selected.includes(name)
        ? selected.filter((item) => item !== name).join(", ")
        : [...selected, name].join(", "),
    );
  return (
    <div className="block text-[12px] text-muted">
      <span>{label}</span>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`${FIELD} mt-1 flex min-h-10 items-center justify-between text-left ${open ? "border-line-strong" : ""}`}
      >
        <span className={value ? "line-clamp-1 text-fg" : "text-faint"}>
          {value || placeholder}
        </span>
        <ChevronDown size={15} className="shrink-0 text-faint" />
      </button>
      {open && (
        <ChoicePicker
          title={label}
          query={query}
          onQueryChange={setQuery}
          options={options}
          selected={selected}
          multiple
          onChoose={(option) => toggle(option.label)}
          onClose={() => {
            setQuery("");
            setOpen(false);
          }}
        />
      )}
    </div>
  );
}

function limits(anchor: Date, view: View): [Date, Date] {
  if (view === "day") return [anchor, anchor];
  if (view === "week") {
    const start = monday(anchor);
    return [start, addDays(start, 6)];
  }
  const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
  const start = monday(first);
  return [start, addDays(start, 41)];
}
function label(start: Date, end: Date, view: View) {
  if (view === "day")
    return start.toLocaleDateString("ru-RU", {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  if (view === "month")
    return start.toLocaleDateString("ru-RU", {
      month: "long",
      year: "numeric",
    });
  return `${start.toLocaleDateString("ru-RU", { day: "numeric", month: "short" })} — ${end.toLocaleDateString("ru-RU", { day: "numeric", month: "short", year: "numeric" })}`;
}

export function LessonsWorkspace() {
  const [anchor, setAnchor] = useState(() => new Date());
  const [view, setView] = useState<View>("week");
  const [tab, setTab] = useState<"calendar" | "list">("calendar");
  const [items, setItems] = useState<Lesson[]>([]);
  const [teachers, setTeachers] = useState<Teacher[]>([]);
  const [status, setStatus] = useState("ALL");
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [edit, setEdit] = useState<Lesson | "new" | null>(null);
  const { selectedBranchId } = useOrganizationBranch();
  const [start, end] = useMemo(() => limits(anchor, view), [anchor, view]);
  const days = useMemo(
    () =>
      Array.from(
        {
          length: Math.round((end.getTime() - start.getTime()) / 86400000) + 1,
        },
        (_, i) => addDays(start, i),
      ),
    [end, start],
  );
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const branch = selectedBranchId
        ? `&branch_id=${encodeURIComponent(selectedBranchId)}`
        : "";
      setItems(
        await api<Lesson[]>(
          `/lessons?date_from=${iso(start)}&date_to=${iso(end)}${branch}`,
        ),
      );
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить уроки.");
    } finally {
      setLoading(false);
    }
  }, [end, selectedBranchId, start]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    let active = true;
    const branch = selectedBranchId
      ? `&branch_id=${encodeURIComponent(selectedBranchId)}`
      : "";
    void api<TeacherPage>(`/teachers?page_size=100&status=ACTIVE${branch}`)
      .then((page) => {
        if (active) setTeachers(page.items);
      })
      .catch(() => {
        // The schedule itself remains useful if the roster is temporarily down.
        if (active) setTeachers([]);
      });
    return () => {
      active = false;
    };
  }, [selectedBranchId]);
  const colorForLesson = useCallback(
    (item: Lesson) => lessonColor(item, teachers),
    [teachers],
  );
  const teacherForLesson = useCallback(
    (item: Lesson) => lessonTeacher(item, teachers),
    [teachers],
  );
  const shown = useMemo(
    () =>
      items.filter(
        (item) =>
          (status === "ALL" || item.status === status) &&
          (!query ||
            [
              item.name,
              item.topic,
              item.subject_name,
              item.room_name,
              names(item.teacher_names),
              names(item.group_names),
              names(item.customer_names),
            ]
              .join(" ")
              .toLowerCase()
              .includes(query.toLowerCase())),
      ),
    [items, query, status],
  );
  const move = (n: number) =>
    setAnchor(
      addDays(anchor, n * (view === "month" ? 30 : view === "week" ? 7 : 1)),
    );
  const openToday = () => {
    setTab("calendar");
    setView("day");
    setAnchor(new Date());
  };
  async function remove(item: Lesson) {
    if (confirm(`Удалить урок «${item.name}»?`)) {
      await api(`/lessons/${item.id}`, { method: "DELETE" });
      await load();
    }
  }
  return (
    <div className="space-y-4">
      <Panel className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line p-3 md:p-4">
          <div className="flex rounded-xl bg-subtle p-1">
            <button
              onClick={() => setTab("calendar")}
              className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-[12px] font-semibold ${tab === "calendar" ? "bg-panel text-heading shadow-sm" : "text-muted"}`}
            >
              <CalendarDays size={15} />
              Календарь
            </button>
            <button
              onClick={() => setTab("list")}
              className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-[12px] font-semibold ${tab === "list" ? "bg-panel text-heading shadow-sm" : "text-muted"}`}
            >
              <List size={15} />
              Список
            </button>
          </div>
          <button
            onClick={() => setEdit("new")}
            className="inline-flex h-10 items-center gap-2 rounded-xl bg-accent px-4 text-[13px] font-bold text-white"
          >
            <Plus size={17} />
            Добавить урок
          </button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 p-3 md:p-4">
          <div className="flex items-center gap-2">
            <button
              onClick={() => move(-1)}
              className="grid h-9 w-9 place-items-center rounded-xl border border-line hover:bg-selected"
            >
              <ChevronLeft size={17} />
            </button>
            <button
              onClick={openToday}
              className="h-9 rounded-xl border border-line px-3 text-[12px] font-semibold hover:bg-selected"
            >
              Сегодня
            </button>
            <button
              onClick={() => move(1)}
              className="grid h-9 w-9 place-items-center rounded-xl border border-line hover:bg-selected"
            >
              <ChevronRight size={17} />
            </button>
            <b className="ml-1 capitalize text-[14px] text-heading">
              {label(start, end, view)}
            </b>
          </div>
          <div className="flex flex-wrap gap-2">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Поиск урока, группы, педагога…"
              className="h-9 w-60 rounded-xl border border-line bg-subtle px-3 text-[12px]"
            />
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              className="h-9 rounded-xl border border-line bg-subtle px-3 text-[12px]"
            >
              <option value="ALL">Все статусы</option>
              <option value="PLANNED">Запланированные</option>
              <option value="DONE">Проведённые</option>
              <option value="CANCELED">Отменённые</option>
            </select>
            {tab === "calendar" && (
              <div className="flex rounded-xl border border-line p-0.5">
                {(["day", "week", "month"] as View[]).map((v) => (
                  <button
                    key={v}
                    onClick={() => setView(v)}
                    className={`rounded-lg px-2.5 py-1.5 text-[11px] font-semibold ${view === v ? "bg-selected text-heading" : "text-muted"}`}
                  >
                    {{ day: "День", week: "Неделя", month: "Месяц" }[v]}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </Panel>
      {error && (
        <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-danger">
          {error}
        </p>
      )}
      {loading ? (
        <Panel className="flex min-h-72 items-center justify-center gap-2 text-muted">
          <Loader2 className="animate-spin" size={18} />
          Загружаем расписание…
        </Panel>
      ) : tab === "list" ? (
        <LessonList
          items={shown}
          colorForLesson={colorForLesson}
          onEdit={setEdit}
          onDelete={remove}
        />
      ) : (
        <>
          <TeacherLegend teachers={teachers} />
          <Schedule
            view={view}
            days={days}
            items={shown}
            anchor={anchor}
            colorForLesson={colorForLesson}
            teacherForLesson={teacherForLesson}
            onEdit={setEdit}
          />
        </>
      )}
      {edit && (
        <Editor
          item={edit === "new" ? null : edit}
          date={iso(anchor)}
          onClose={() => setEdit(null)}
          onSaved={async () => {
            setEdit(null);
            await load();
          }}
        />
      )}
    </div>
  );
}

function LessonList({
  items,
  colorForLesson,
  onEdit,
  onDelete,
}: {
  items: Lesson[];
  colorForLesson: (item: Lesson) => string;
  onEdit: (i: Lesson) => void;
  onDelete: (i: Lesson) => Promise<void>;
}) {
  return (
    <Panel className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1080px] text-left text-[12px]">
          <thead className="border-b border-line bg-subtle text-muted">
            <tr>
              <th className="px-4 py-3">Дата</th>
              <th className="px-4 py-3">Участники</th>
              <th className="px-4 py-3">Время</th>
              <th className="px-4 py-3">Длительность</th>
              <th className="px-4 py-3">Педагоги</th>
              <th className="px-4 py-3">Предмет / тема</th>
              <th className="px-4 py-3">Аудитория</th>
              <th className="px-4 py-3">Статус</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id} className="border-b border-line hover:bg-subtle">
                <td className="px-4 py-3 whitespace-nowrap font-semibold">
                  {fmt(i.lesson_date, {
                    day: "2-digit",
                    month: "2-digit",
                    year: "numeric",
                  })}
                </td>
                <td className="max-w-48 px-4 py-3">
                  {names(i.group_names) || names(i.customer_names) || "—"}
                </td>
                <td className="px-4 py-3 whitespace-nowrap text-muted">
                  {i.time_from}–{i.time_to}
                </td>
                <td className="px-4 py-3 whitespace-nowrap text-muted">
                  {duration(i.time_from, i.time_to)}
                </td>
                <td className="max-w-48 px-4 py-3">
                  {i.teacher_names.length ? (
                    <span className="inline-flex items-center gap-2">
                      <span
                        aria-hidden="true"
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ backgroundColor: colorForLesson(i) }}
                      />
                      {names(i.teacher_names)}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td className="px-4 py-3">
                  <b>{i.subject_name || i.name}</b>
                  {i.topic && (
                    <span className="mt-1 block text-muted">{i.topic}</span>
                  )}
                </td>
                <td className="px-4 py-3">{i.room_name || "—"}</td>
                <td className="px-4 py-3">
                  <span className="rounded-full border border-line px-2 py-1 text-[10px]">
                    {STATUS[i.status] ?? i.status}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <button
                    onClick={() => onEdit(i)}
                    className="p-2 text-muted hover:text-heading"
                  >
                    <Pencil size={15} />
                  </button>
                  <button
                    onClick={() => void onDelete(i)}
                    className="p-2 text-muted hover:text-danger"
                  >
                    <Trash2 size={15} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {items.length === 0 && (
        <p className="p-12 text-center text-muted">
          Уроков по выбранным условиям нет.
        </p>
      )}
    </Panel>
  );
}

function TeacherLegend({ teachers }: { teachers: Teacher[] }) {
  if (!teachers.length) return null;
  // AlfaCRM can keep several technical teacher records with the same visible
  // name. Keep those records for lesson matching, but do not repeat one name
  // several times in the human-facing schedule legend.
  const visibleTeachers = Array.from(
    new Map(teachers.map((teacher) => [teacher.full_name, teacher])).values(),
  );
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-1 text-[11px] text-muted">
      {visibleTeachers.map((teacher) => (
        <span
          key={teacher.id}
          className="inline-flex max-w-48 items-center gap-1.5 truncate"
        >
          <span
            aria-hidden="true"
            className="h-2.5 w-2.5 shrink-0 rounded-sm"
            style={{ backgroundColor: teacher.color || FALLBACK_LESSON_COLOR }}
          />
          <span className="truncate">{teacher.full_name}</span>
        </span>
      ))}
    </div>
  );
}

function Schedule({
  view,
  days,
  items,
  anchor,
  colorForLesson,
  teacherForLesson,
  onEdit,
}: {
  view: View;
  days: Date[];
  items: Lesson[];
  anchor: Date;
  colorForLesson: (item: Lesson) => string;
  teacherForLesson: (item: Lesson) => LessonTeacher;
  onEdit: (i: Lesson) => void;
}) {
  if (view === "day") {
    return (
      <TeacherDaySchedule
        date={anchor}
        items={items.filter((item) => item.lesson_date === iso(anchor))}
        teacherForLesson={teacherForLesson}
        onEdit={onEdit}
      />
    );
  }
  if (view === "month")
    return (
      <div className="grid grid-cols-7 overflow-hidden rounded-2xl border border-line bg-panel">
        {["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((d) => (
          <b
            key={d}
            className="border-b border-r border-line bg-subtle p-2 text-center text-[11px] text-muted"
          >
            {d}
          </b>
        ))}
        {days.map((d) => (
          <div
            key={iso(d)}
            className={`min-h-32 border-b border-r border-line p-2 ${d.getMonth() !== anchor.getMonth() ? "bg-subtle/40" : ""}`}
          >
            <b className="text-[12px]">{d.getDate()}</b>
            {items
              .filter((i) => i.lesson_date === iso(d))
              .slice(0, 3)
              .map((i) => (
                <button
                  key={i.id}
                  onClick={() => onEdit(i)}
                  className="mt-1 block w-full truncate rounded px-1.5 py-1 text-left text-[10px] font-medium text-white shadow-sm transition-opacity hover:opacity-85"
                  style={{ backgroundColor: colorForLesson(i) }}
                >
                  {i.time_from} {i.subject_name || i.name}
                </button>
              ))}
          </div>
        ))}
      </div>
    );
  const columns = days;
  return (
    <Panel className="overflow-x-auto">
      <div className="min-w-[900px]">
        <div
          className="grid border-b border-line"
          style={{
            gridTemplateColumns: `64px repeat(${columns.length}, minmax(130px, 1fr))`,
          }}
        >
          <div />
          {columns.map((d) => (
            <div key={iso(d)} className="border-l border-line p-3 text-center">
              <b className="block text-[12px] capitalize">
                {d.toLocaleDateString("ru-RU", { weekday: "short" })}
              </b>
              <span className="text-xl font-bold">{d.getDate()}</span>
            </div>
          ))}
        </div>
        <div
          className="relative grid"
          style={{
            gridTemplateColumns: `64px repeat(${columns.length}, minmax(130px, 1fr))`,
          }}
        >
          {Array.from({ length: 13 }, (_, h) => (
            <div key={h} className="contents">
              <div className="h-16 border-b border-line p-2 text-right text-[11px] text-muted">
                {String(h + 8).padStart(2, "0")}:00
              </div>
              {columns.map((d) => (
                <div
                  key={`${iso(d)}${h}`}
                  className="h-16 border-b border-l border-line"
                />
              ))}
            </div>
          ))}
          {columns.flatMap((d, col) =>
            items
              .filter((i) => i.lesson_date === iso(d))
              .map((i) => (
                <Block
                  key={i.id}
                  item={i}
                  col={col}
                  total={columns.length}
                  color={colorForLesson(i)}
                  onClick={() => onEdit(i)}
                />
              )),
          )}
        </div>
      </div>
    </Panel>
  );
}

function TeacherDaySchedule({
  date,
  items,
  teacherForLesson,
  onEdit,
}: {
  date: Date;
  items: Lesson[];
  teacherForLesson: (item: Lesson) => LessonTeacher;
  onEdit: (item: Lesson) => void;
}) {
  const lanes = Array.from(
    new Map(
      items.map((item) => {
        const teacher = teacherForLesson(item);
        return [teacher.key, teacher] as const;
      }),
    ).values(),
  );
  const laneIndex = new Map(
    lanes.map((teacher, index) => [teacher.key, index]),
  );
  const laneCount = Math.max(1, lanes.length);
  const gridColumns = `64px repeat(${laneCount}, minmax(112px, 1fr))`;
  return (
    <Panel className="overflow-x-auto">
      <div
        className="min-w-[900px]"
        style={{ minWidth: `${64 + laneCount * 112}px` }}
      >
        <div
          className="grid border-b border-line"
          style={{ gridTemplateColumns: gridColumns }}
        >
          <div className="p-3" />
          {lanes.map((teacher) => (
            <div
              key={teacher.key}
              className="min-w-0 border-l border-line p-2 text-center"
              title={teacher.name}
            >
              <span className="inline-flex max-w-full items-center gap-1.5 text-[11px] font-semibold text-heading">
                <span
                  className="h-2.5 w-2.5 shrink-0 rounded-sm"
                  style={{ backgroundColor: teacher.color }}
                />
                <span className="truncate">{teacher.name}</span>
              </span>
            </div>
          ))}
        </div>
        <div
          className="grid border-b border-line"
          style={{ gridTemplateColumns: gridColumns }}
        >
          <div className="p-2" />
          <div
            className="p-2 text-center text-[12px] font-semibold text-muted"
            style={{ gridColumn: `span ${laneCount}` }}
          >
            {date.toLocaleDateString("ru-RU", {
              weekday: "long",
              day: "numeric",
              month: "long",
            })}
          </div>
        </div>
        <div
          className="relative grid"
          style={{ gridTemplateColumns: gridColumns }}
        >
          {Array.from({ length: 13 }, (_, hour) => (
            <div key={hour} className="contents">
              <div className="h-16 border-b border-line p-2 text-right text-[11px] text-muted">
                {String(hour + 8).padStart(2, "0")}:00
              </div>
              {Array.from({ length: laneCount }, (_, lane) => (
                <div
                  key={lane}
                  className="h-16 border-b border-l border-line"
                />
              ))}
            </div>
          ))}
          {items.map((item) => {
            const teacher = teacherForLesson(item);
            return (
              <Block
                key={item.id}
                item={item}
                col={laneIndex.get(teacher.key) ?? 0}
                total={laneCount}
                color={teacher.color}
                onClick={() => onEdit(item)}
              />
            );
          })}
        </div>
      </div>
    </Panel>
  );
}
function Block({
  item,
  col,
  total,
  color,
  onClick,
}: {
  item: Lesson;
  col: number;
  total: number;
  color: string;
  onClick: () => void;
}) {
  const [h, m] = item.time_from.split(":").map(Number);
  const [eh, em] = item.time_to.split(":").map(Number);
  const top = (h - 8) * 64 + (m / 60) * 64;
  const height = Math.max(30, ((eh * 60 + em - h * 60 - m) / 60) * 64);
  return (
    <button
      onClick={onClick}
      className="absolute z-10 overflow-hidden rounded-r-lg border-l-4 border-white/80 px-2 py-1 text-left text-[10px] font-medium text-white shadow-sm transition-opacity hover:opacity-85 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
      style={{
        backgroundColor: color,
        left: `calc(64px + ${col} * (100% - 64px) / ${total} + 3px)`,
        width: `calc((100% - 64px) / ${total} - 6px)`,
        top,
        height,
      }}
    >
      <b className="block truncate">
        {item.time_from}–{item.time_to} · {item.subject_name || item.name}
      </b>
      <span className="block truncate">
        {names(item.group_names) ||
          names(item.customer_names) ||
          names(item.teacher_names)}
      </span>
    </button>
  );
}

function Editor({
  item,
  date,
  onClose,
  onSaved,
}: {
  item: Lesson | null;
  date: string;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [mode, setMode] = useState<"group" | "individual">(
    item?.group_names.length ? "group" : "individual",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [f, setF] = useState({
    name: item?.name ?? "",
    lesson_date: item?.lesson_date ?? date,
    time_from: item?.time_from ?? "09:00",
    time_to: item?.time_to ?? "10:00",
    subject_name: item?.subject_name ?? "",
    topic: item?.topic ?? "",
    room_name: item?.room_name ?? "",
    teacher_names: names(item?.teacher_names),
    group_names: names(item?.group_names),
    customer_names: names(item?.customer_names),
    note: item?.note ?? "",
    status: item?.status ?? "PLANNED",
  });
  const [rooms, setRooms] = useState<Choice[]>([]);
  const [subjects, setSubjects] = useState<Choice[]>([]);
  const [contacts, setContacts] = useState<Choice[]>([]);
  const [teachers, setTeachers] = useState<Choice[]>([]);
  const [topics, setTopics] = useState<Choice[]>([]);
  useEffect(() => {
    let alive = true;
    const topicStart = new Date(`${date}T12:00:00`);
    topicStart.setDate(topicStart.getDate() - 45);
    const topicEnd = new Date(`${date}T12:00:00`);
    topicEnd.setDate(topicEnd.getDate() + 45);
    void Promise.all([
      api<EducationRecord[]>("/education/resources/room?limit=2000"),
      api<EducationRecord[]>("/education/resources/subject?limit=2000"),
      api<
        Array<{
          id: string;
          first_name: string;
          last_name: string | null;
          phone: string | null;
        }>
      >("/contacts"),
      api<TeacherPage>("/teachers?page_size=100"),
      api<Lesson[]>(
        `/lessons?date_from=${iso(topicStart)}&date_to=${iso(topicEnd)}`,
      ),
    ])
      .then(([roomRows, subjectRows, contactRows, teacherPage, lessonRows]) => {
        if (!alive) return;
        const choices = (rows: EducationRecord[]) =>
          rows
            .map((row) => ({
              value: row.id,
              label: String(
                row.data.name ?? row.data.title ?? `#${row.external_id}`,
              ),
            }))
            .filter((choice) => choice.label !== "#");
        setRooms(choices(roomRows));
        setSubjects(choices(subjectRows));
        setContacts(
          contactRows.map((contact) => ({
            value: contact.id,
            label: [contact.first_name, contact.last_name]
              .filter(Boolean)
              .join(" "),
            hint: contact.phone ?? undefined,
          })),
        );
        setTeachers(
          teacherPage.items.map((teacher) => ({
            value: teacher.id,
            label: teacher.full_name,
          })),
        );
        setTopics(
          Array.from(
            new Set(
              [f.topic, ...lessonRows.map((lesson) => lesson.topic)].filter(
                (topic): topic is string => Boolean(topic),
              ),
            ),
          ).map((topic) => ({ value: topic, label: topic })),
        );
      })
      .catch(() => {
        /* The form remains usable if an optional directory is empty. */
      });
    return () => {
      alive = false;
    };
  }, [date]);
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }));
  const array = (v: string) =>
    v
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
  async function save() {
    setBusy(true);
    setError("");
    try {
      await api(item ? `/lessons/${item.id}` : "/lessons", {
        method: item ? "PATCH" : "POST",
        body: JSON.stringify({
          ...f,
          teacher_names: array(f.teacher_names),
          group_names: mode === "group" ? array(f.group_names) : [],
          customer_names: mode === "individual" ? array(f.customer_names) : [],
        }),
      });
      await onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось сохранить урок.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div
      className="fixed inset-0 z-[80] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <Panel className="max-h-[calc(100dvh-32px)] w-full max-w-3xl overflow-y-auto p-5">
        <div className="mb-4">
          <h2 className="text-lg font-bold text-heading">
            {item ? "Изменить урок" : "Запланировать урок"}
          </h2>
          <p className="text-[12px] text-muted">
            Дата, время, аудитория, участники, педагог и тема.
          </p>
        </div>
        {error && (
          <p className="mb-3 rounded-xl bg-danger-soft p-3 text-danger">
            {error}
          </p>
        )}
        <div className="mb-4 flex rounded-xl bg-subtle p-1">
          <button
            onClick={() => setMode("group")}
            className={`flex-1 rounded-lg p-2 text-[12px] font-semibold ${mode === "group" ? "bg-panel shadow-sm" : "text-muted"}`}
          >
            <UsersRound className="mr-1 inline" size={14} />
            Групповой
          </button>
          <button
            onClick={() => setMode("individual")}
            className={`flex-1 rounded-lg p-2 text-[12px] font-semibold ${mode === "individual" ? "bg-panel shadow-sm" : "text-muted"}`}
          >
            <Users className="mr-1 inline" size={14} />
            Индивидуальный
          </button>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="sm:col-span-2 text-[12px] text-muted">
            Название
            <input
              className={`${FIELD} mt-1`}
              value={f.name}
              onChange={(e) => set("name", e.target.value)}
            />
          </label>
          <label className="text-[12px] text-muted">
            Дата
            <input
              type="date"
              className={`${FIELD} mt-1`}
              value={f.lesson_date}
              onChange={(e) => set("lesson_date", e.target.value)}
            />
          </label>
          <label className="text-[12px] text-muted">
            Статус
            <select
              className={`${FIELD} mt-1`}
              value={f.status}
              onChange={(e) => set("status", e.target.value)}
            >
              {Object.entries(STATUS).map(([key, value]) => (
                <option key={key} value={key}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[12px] text-muted">
            Начало
            <input
              type="time"
              className={`${FIELD} mt-1`}
              value={f.time_from}
              onChange={(e) => set("time_from", e.target.value)}
            />
          </label>
          <label className="text-[12px] text-muted">
            Окончание
            <input
              type="time"
              className={`${FIELD} mt-1`}
              value={f.time_to}
              onChange={(e) => set("time_to", e.target.value)}
            />
          </label>
          <SearchSelect
            label="Предмет"
            value={f.subject_name}
            options={subjects}
            placeholder="Выберите предмет"
            onChange={(value) => set("subject_name", value)}
          />
          <SearchSelect
            label="Аудитория"
            value={f.room_name}
            options={rooms}
            placeholder="Не задана"
            onChange={(value) => set("room_name", value)}
          />
          <div className="sm:col-span-2">
            {mode === "group" ? (
              <label className="block text-[12px] text-muted">
                Группа или группы через запятую
                <input
                  className={`${FIELD} mt-1`}
                  value={f.group_names}
                  onChange={(e) => set("group_names", e.target.value)}
                />
              </label>
            ) : (
              <SearchSelect
                label="Клиент или лид"
                value={f.customer_names}
                options={contacts}
                placeholder="Введите для поиска"
                onChange={(value) => set("customer_names", value)}
              />
            )}
          </div>
          <div className="sm:col-span-2">
            <MultiSearchSelect
              label="Педагоги"
              value={f.teacher_names}
              options={teachers}
              placeholder="Выберите одного или нескольких педагогов"
              onChange={(value) => set("teacher_names", value)}
            />
          </div>
          <div className="sm:col-span-2">
            <SearchSelect
              label="Тема"
              value={f.topic}
              options={topics}
              placeholder="Не задана"
              onChange={(value) => set("topic", value)}
            />
          </div>
          <label className="sm:col-span-2 text-[12px] text-muted">
            Комментарий
            <textarea
              className={`${FIELD} mt-1 min-h-20`}
              value={f.note}
              onChange={(e) => set("note", e.target.value)}
            />
          </label>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-xl border border-line px-4 py-2"
          >
            Отмена
          </button>
          <button
            disabled={busy || !f.name}
            onClick={() => void save()}
            className="rounded-xl bg-accent px-4 py-2 font-bold text-white disabled:opacity-50"
          >
            {busy ? "Сохранение…" : item ? "Сохранить" : "Запланировать"}
          </button>
        </div>
      </Panel>
    </div>
  );
}
