import type { Contact, Lead, Member, Pipeline, Stage } from "@/lib/contracts";
import type { PillTone } from "@/components/ui/controls";

/* ==========================================================================
   The client row.

   A "client" in this workspace is a lead record. There is no second table and
   no mirror: the list, the funnel and the card all read `/leads`, so anything
   changed in one is visible in the others on the next load. Everything here is
   derived from what the API actually returns — no field is invented to fill a
   column, and a column with no data behind it shows "—" rather than a guess.
   ========================================================================== */

export type ClientRow = {
  id: string;
  lead: Lead;
  contact: Contact | null;
  stage: Stage | undefined;
  pipeline: Pipeline | undefined;
  owner: Member | undefined;
  /** Contact's real name when there is one, otherwise the lead title. */
  name: string;
  phone: string;
  email: string;
  source: string;
  createdAt: string;
  /** Most recent message in either direction. Null when nothing was ever sent. */
  lastContactAt: string | null;
  nextContactAt: string | null;
  /** The planned touch is in the past. Derived here rather than in the row so
   *  the list stays a pure render of the data it was handed. */
  overdue: boolean;
  archived: boolean;
  status: { label: string; tone: PillTone };
  /** Secondary state worth surfacing next to the funnel stage, if any. */
  flag: { label: string; tone: PillTone } | null;
  /** Everything searchable about this row, pre-lowercased. */
  haystack: string;
};

function fullName(contact: Contact | null): string {
  if (!contact) return "";
  return [contact.first_name, contact.last_name].filter(Boolean).join(" ").trim();
}

/** The funnel step, in the organization's own words. */
function statusOf(lead: Lead, stage: Stage | undefined, firstStageId: string | undefined): ClientRow["status"] {
  if (lead.touch_status === "ARCHIVED") return { label: "Архив", tone: "quiet" };
  const type = (stage?.type ?? "OPEN").toUpperCase();
  if (type === "WON") return { label: stage?.name ?? "Успешно", tone: "success" };
  if (type === "LOST") return { label: stage?.name ?? "Закрыт", tone: "danger" };
  if (stage && stage.id === firstStageId) return { label: stage.name, tone: "info" };
  return { label: stage?.name ?? "Без этапа", tone: "neutral" };
}

/** What the autopilot is doing, when that is not simply "nothing notable". */
function flagOf(lead: Lead): ClientRow["flag"] {
  if (lead.touch_status === "ARCHIVED") return null;
  if (lead.ai_paused) return { label: "AI на паузе", tone: "warn" };
  if (lead.touch_status === "WAITING_REVIEW") return { label: "Ждёт подтверждения", tone: "warn" };
  if (lead.touch_status === "DELETE_PENDING") return { label: "К удалению", tone: "danger" };
  if (lead.touch_status === "ARCHIVE_PENDING") return { label: "К архиву", tone: "quiet" };
  if (lead.first_touch_pending && lead.next_touch_at) return { label: "Первое касание", tone: "info" };
  if (["NEEDS_DATE", "NEEDS_PLAN"].includes(lead.touch_status ?? "")) return { label: "Нужен план", tone: "warn" };
  return null;
}

export function buildRows(
  leads: readonly Lead[],
  contacts: readonly Contact[],
  pipelines: readonly Pipeline[],
  members: Map<string, Member>,
): ClientRow[] {
  const contactsById = new Map(contacts.map((contact) => [contact.id, contact]));
  const stagesById = new Map<string, Stage>();
  const firstStageByPipeline = new Map<string, string>();
  for (const pipeline of pipelines) {
    const ordered = [...pipeline.stages].sort((a, b) => a.position - b.position);
    if (ordered[0]) firstStageByPipeline.set(pipeline.id, ordered[0].id);
    for (const stage of ordered) stagesById.set(stage.id, stage);
  }
  const pipelinesById = new Map(pipelines.map((pipeline) => [pipeline.id, pipeline]));
  const now = Date.now();

  return leads.map((lead) => {
    const contact = (lead.contact_id ? contactsById.get(lead.contact_id) : undefined) ?? null;
    const stage = stagesById.get(lead.stage_id);
    const owner = lead.responsible_membership_id ? members.get(lead.responsible_membership_id) : undefined;
    const name = fullName(contact) || lead.title;
    const phone = (contact?.phone || contact?.whatsapp || "").trim();
    const email = (contact?.email ?? "").trim();
    const touches = [lead.last_touch_at, lead.last_incoming_at].filter(Boolean) as string[];

    return {
      id: lead.id,
      lead,
      contact,
      stage,
      pipeline: pipelinesById.get(lead.pipeline_id),
      owner,
      name,
      phone,
      email,
      source: (lead.source ?? "").trim(),
      createdAt: lead.created_at,
      lastContactAt:
        touches.length === 0
          ? null
          : touches.reduce((latest, value) => (new Date(value) > new Date(latest) ? value : latest)),
      nextContactAt: lead.next_touch_at,
      overdue: Boolean(lead.next_touch_at) && new Date(lead.next_touch_at!).getTime() < now,
      archived: lead.touch_status === "ARCHIVED",
      status: statusOf(lead, stage, firstStageByPipeline.get(lead.pipeline_id)),
      flag: flagOf(lead),
      haystack: [
        name,
        lead.title,
        lead.id,
        phone,
        email,
        contact?.telegram ?? "",
        contact?.instagram ?? "",
        lead.source ?? "",
        lead.notes ?? "",
        stage?.name ?? "",
        // Custom field values are searchable too: for many organizations that is
        // where the identifier a manager actually remembers lives.
        Object.values(lead.custom_data ?? {})
          .filter((value) => typeof value === "string" || typeof value === "number")
          .join(" "),
      ]
        .join(" ")
        .toLocaleLowerCase("ru-RU"),
    };
  });
}

/* --- Filtering ----------------------------------------------------------- */

export type NextContactFilter = "any" | "overdue" | "today" | "week" | "none";

export type ClientFilters = {
  stageId: string;
  ownerId: string;
  source: string;
  createdFrom: string;
  createdTo: string;
  nextContact: NextContactFilter;
  hasPhone: boolean;
  hasEmail: boolean;
  /** Custom field key → required value. Empty string means "not filtered". */
  custom: Record<string, string>;
};

export const NO_OWNER = "__none__";

export const EMPTY_FILTERS: ClientFilters = {
  stageId: "",
  ownerId: "",
  source: "",
  createdFrom: "",
  createdTo: "",
  nextContact: "any",
  hasPhone: false,
  hasEmail: false,
  custom: {},
};

export function countActiveFilters(filters: ClientFilters): number {
  return (
    (filters.stageId ? 1 : 0) +
    (filters.ownerId ? 1 : 0) +
    (filters.source ? 1 : 0) +
    (filters.createdFrom ? 1 : 0) +
    (filters.createdTo ? 1 : 0) +
    (filters.nextContact !== "any" ? 1 : 0) +
    (filters.hasPhone ? 1 : 0) +
    (filters.hasEmail ? 1 : 0) +
    Object.values(filters.custom).filter(Boolean).length
  );
}

const DAY = 86_400_000;

function matchesNextContact(row: ClientRow, mode: NextContactFilter): boolean {
  if (mode === "any") return true;
  if (!row.nextContactAt) return mode === "none";
  if (mode === "none") return false;
  const due = new Date(row.nextContactAt).getTime();
  const now = Date.now();
  if (mode === "overdue") return due < now;
  const endOfToday = new Date();
  endOfToday.setHours(23, 59, 59, 999);
  if (mode === "today") return due <= endOfToday.getTime();
  return due <= now + 7 * DAY;
}

export function applyFilters(rows: readonly ClientRow[], filters: ClientFilters, query: string): ClientRow[] {
  const needle = query.trim().toLocaleLowerCase("ru-RU");
  const from = filters.createdFrom ? new Date(`${filters.createdFrom}T00:00:00`).getTime() : null;
  // Inclusive upper bound: a user picking the same day twice means "that day".
  const to = filters.createdTo ? new Date(`${filters.createdTo}T23:59:59`).getTime() : null;
  const custom = Object.entries(filters.custom).filter(([, value]) => value !== "");

  return rows.filter((row) => {
    if (needle && !row.haystack.includes(needle)) return false;
    if (filters.stageId && row.lead.stage_id !== filters.stageId) return false;
    if (filters.ownerId) {
      const owner = row.lead.responsible_membership_id;
      if (filters.ownerId === NO_OWNER ? Boolean(owner) : owner !== filters.ownerId) return false;
    }
    if (filters.source && row.source !== filters.source) return false;
    if (filters.hasPhone && !row.phone) return false;
    if (filters.hasEmail && !row.email) return false;
    if (from !== null && new Date(row.createdAt).getTime() < from) return false;
    if (to !== null && new Date(row.createdAt).getTime() > to) return false;
    if (!matchesNextContact(row, filters.nextContact)) return false;
    for (const [key, wanted] of custom) {
      if (String(row.lead.custom_data?.[key] ?? "") !== wanted) return false;
    }
    return true;
  });
}

/* --- Formatting ---------------------------------------------------------- */

const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

/** "12 мар", or "12 мар 2024" once the year stops being obvious. */
export function formatDay(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return `${date.getDate()} ${MONTHS[date.getMonth()]}${sameYear ? "" : ` ${date.getFullYear()}`}`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

/**
 * "5 мин назад", "через 2 д". Past and future in one function because the two
 * columns that use it — last contact and next contact — sit side by side and
 * must round the same way.
 */
export function formatRelative(iso: string | null | undefined): string {
  if (!iso) return "—";
  const time = new Date(iso).getTime();
  if (Number.isNaN(time)) return "—";
  const delta = time - Date.now();
  const ahead = delta > 0;
  const minutes = Math.round(Math.abs(delta) / 60_000);
  const body =
    minutes < 1
      ? "только что"
      : minutes < 60
        ? `${minutes} мин`
        : minutes < 1440
          ? `${Math.round(minutes / 60)} ч`
          : minutes < 43_200
            ? `${Math.round(minutes / 1440)} дн`
            : formatDay(iso);
  if (body === "только что" || body === formatDay(iso)) return body;
  return ahead ? `через ${body}` : `${body} назад`;
}

export function csvEscape(value: string): string {
  return /[",;\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

/** Semicolon-delimited with a BOM: what Excel in a ru-RU locale opens correctly. */
export function rowsToCsv(rows: readonly ClientRow[]): string {
  const header = [
    "ID",
    "Клиент",
    "Этап",
    "Телефон",
    "Email",
    "Ответственный",
    "Источник",
    "Создан",
    "Последний контакт",
    "Следующий контакт",
    "AI",
    "Примечание",
  ];
  const lines = rows.map((row) =>
    [
      row.id,
      row.name,
      row.status.label,
      row.phone,
      row.email,
      row.owner?.full_name ?? "",
      row.source,
      formatDateTime(row.createdAt),
      formatDateTime(row.lastContactAt),
      formatDateTime(row.nextContactAt),
      row.lead.ai_paused ? "на паузе" : "активен",
      row.lead.notes ?? "",
    ]
      .map((cell) => csvEscape(String(cell)))
      .join(";"),
  );
  return `﻿${[header.join(";"), ...lines].join("\r\n")}`;
}
