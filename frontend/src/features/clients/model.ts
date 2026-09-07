import type { Company, Contact, Lead, Member, Pipeline, Stage } from "@/lib/contracts";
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
  /** The organization this client is filed under, when it is a юр. лицо. */
  company: Company | undefined;
  /** Contact's real name when there is one, otherwise the lead title. */
  name: string;
  phone: string;
  email: string;
  whatsapp: string;
  source: string;
  createdAt: string;
  birthDate: string | null;
  /** 1–12, or null. Precomputed so the "birthday this month" chip is a compare. */
  birthMonth: number | null;
  /** `estimated_value` — the money the organization itself attached to the card.
   *  Not an account balance: this backend has no ledger. */
  amount: number | null;
  currency: string;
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
  /** Every number on the row reduced to digits, so a query can be compared the
   *  same way regardless of how either side was punctuated. */
  phoneDigits: string;
};

function fullName(contact: Contact | null): string {
  if (!contact) return "";
  return [contact.last_name, contact.first_name].filter(Boolean).join(" ").trim();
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
  companies: readonly Company[] = [],
): ClientRow[] {
  const contactsById = new Map(contacts.map((contact) => [contact.id, contact]));
  const companiesById = new Map(companies.map((company) => [company.id, company]));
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
    const companyId = contact?.company_id ?? lead.company_id ?? null;
    const name = fullName(contact) || lead.title;
    const phone = (contact?.phone || contact?.whatsapp || "").trim();
    const email = (contact?.email ?? "").trim();
    const birthDate = contact?.birth_date ?? null;
    const touches = [lead.last_touch_at, lead.last_incoming_at].filter(Boolean) as string[];
    const amount = lead.estimated_value === null ? null : Number(lead.estimated_value);

    return {
      id: lead.id,
      lead,
      contact,
      stage,
      pipeline: pipelinesById.get(lead.pipeline_id),
      owner,
      company: companyId ? companiesById.get(companyId) : undefined,
      name,
      phone,
      email,
      whatsapp: (contact?.whatsapp ?? "").trim(),
      source: (lead.source ?? "").trim(),
      createdAt: lead.created_at,
      birthDate,
      birthMonth: birthDate ? Number(birthDate.slice(5, 7)) || null : null,
      amount: amount !== null && Number.isFinite(amount) ? amount : null,
      currency: lead.currency ?? "",
      lastContactAt:
        touches.length === 0
          ? null
          : touches.reduce((latest, value) => (new Date(value) > new Date(latest) ? value : latest)),
      nextContactAt: lead.next_touch_at,
      overdue: Boolean(lead.next_touch_at) && new Date(lead.next_touch_at!).getTime() < now,
      archived: lead.touch_status === "ARCHIVED",
      status: statusOf(lead, stage, firstStageByPipeline.get(lead.pipeline_id)),
      flag: flagOf(lead),
      phoneDigits: [phone, contact?.phone ?? "", contact?.whatsapp ?? ""].join(" ").replace(/\D/g, " ").trim(),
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
        companyId ? (companiesById.get(companyId)?.name ?? "") : "",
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

/* --- Quick filters -------------------------------------------------------- */

/**
 * The chip row above the table.
 *
 * Each one maps to a field this backend actually stores. AlfaCRM's «Без группы»
 * and «С группой» have no counterpart here — there is no group entity — so the
 * two slots are filled by distinctions this data can really make.
 */
export type QuickFilter = "current" | "mine" | "unassigned" | "companies" | "birthday" | "archived";

export const QUICK_FILTERS: ReadonlyArray<{ value: QuickFilter; label: string }> = [
  { value: "current", label: "Текущие" },
  { value: "mine", label: "Я ответственный" },
  { value: "unassigned", label: "Без ответственного" },
  { value: "companies", label: "Юр. лица" },
  { value: "birthday", label: "Д/р в этом месяце" },
  { value: "archived", label: "Архивные" },
];

export function matchesQuick(row: ClientRow, quick: QuickFilter, myMembershipId: string | null): boolean {
  switch (quick) {
    case "archived":
      return row.archived;
    case "mine":
      return !row.archived && Boolean(myMembershipId) && row.lead.responsible_membership_id === myMembershipId;
    case "unassigned":
      return !row.archived && !row.lead.responsible_membership_id;
    case "companies":
      return !row.archived && Boolean(row.company);
    case "birthday":
      return !row.archived && row.birthMonth === new Date().getMonth() + 1;
    default:
      return !row.archived;
  }
}

/* --- Filtering ----------------------------------------------------------- */

export type NextContactFilter = "any" | "overdue" | "today" | "week" | "none";

/** The autopilot touch states the funnel has always been filterable by. */
export type TouchScope = "any" | "needs_plan" | "completed" | "stopped";

export const TOUCH_SCOPES: ReadonlyArray<{ value: TouchScope; label: string }> = [
  { value: "any", label: "Любое" },
  { value: "needs_plan", label: "Без плана / нужна дата" },
  { value: "completed", label: "Цепочка завершена" },
  { value: "stopped", label: "На паузе / без инициативы" },
];

export function inTouchScope(lead: Lead, scope: TouchScope): boolean {
  if (scope === "completed") return ["COMPLETED", "SENT"].includes(lead.touch_status ?? "");
  if (scope === "needs_plan")
    return (
      ["NEEDS_DATE", "NEEDS_PLAN"].includes(lead.touch_status ?? "") ||
      (lead.status === "OPEN" &&
        !lead.ai_paused &&
        !lead.next_touch_at &&
        (!lead.touch_status || ["PLANNED", "RETRY"].includes(lead.touch_status)))
    );
  if (scope === "stopped")
    return lead.ai_paused || ["CANCELLED", "PAUSED", "WAITING_REVIEW"].includes(lead.touch_status ?? "");
  return true;
}

export type ClientFilters = {
  name: string;
  phone: string;
  stageId: string;
  ownerId: string;
  companyId: string;
  source: string;
  createdFrom: string;
  createdTo: string;
  /** Birthday within this calendar month, "01".."12". Empty means any. */
  birthMonth: string;
  nextContact: NextContactFilter;
  touch: TouchScope;
  hasPhone: boolean;
  hasEmail: boolean;
  /** Custom field key → required value. Empty string means "not filtered". */
  custom: Record<string, string>;
};

export const NO_OWNER = "__none__";
export const NO_COMPANY = "__none__";

export const EMPTY_FILTERS: ClientFilters = {
  name: "",
  phone: "",
  stageId: "",
  ownerId: "",
  companyId: "",
  source: "",
  createdFrom: "",
  createdTo: "",
  birthMonth: "",
  nextContact: "any",
  touch: "any",
  hasPhone: false,
  hasEmail: false,
  custom: {},
};

export function countActiveFilters(filters: ClientFilters): number {
  return (
    (filters.name ? 1 : 0) +
    (filters.phone ? 1 : 0) +
    (filters.stageId ? 1 : 0) +
    (filters.ownerId ? 1 : 0) +
    (filters.companyId ? 1 : 0) +
    (filters.source ? 1 : 0) +
    (filters.createdFrom ? 1 : 0) +
    (filters.createdTo ? 1 : 0) +
    (filters.birthMonth ? 1 : 0) +
    (filters.nextContact !== "any" ? 1 : 0) +
    (filters.touch !== "any" ? 1 : 0) +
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
  // A typed number is compared digit-to-digit as well as literally, so "747 629",
  // "+7 747" and "7476294829" all reach the same client whatever the stored format.
  const needleDigits = needle.replace(/\D/g, "");
  const digitSearch = needleDigits.length >= 3;
  const name = filters.name.trim().toLocaleLowerCase("ru-RU");
  // Compared digit-to-digit, so the stored format never has to match what was typed.
  const phone = filters.phone.replace(/\D/g, "");
  const from = filters.createdFrom ? new Date(`${filters.createdFrom}T00:00:00`).getTime() : null;
  // Inclusive upper bound: a user picking the same day twice means "that day".
  const to = filters.createdTo ? new Date(`${filters.createdTo}T23:59:59`).getTime() : null;
  const custom = Object.entries(filters.custom).filter(([, value]) => value !== "");

  return rows.filter((row) => {
    if (needle && !row.haystack.includes(needle)) {
      if (!digitSearch || !row.phoneDigits.includes(needleDigits)) return false;
    }
    if (name && !row.name.toLocaleLowerCase("ru-RU").includes(name)) return false;
    if (phone && !row.phone.replace(/\D/g, "").includes(phone)) return false;
    if (filters.stageId && row.lead.stage_id !== filters.stageId) return false;
    if (filters.ownerId) {
      const owner = row.lead.responsible_membership_id;
      if (filters.ownerId === NO_OWNER ? Boolean(owner) : owner !== filters.ownerId) return false;
    }
    if (filters.companyId) {
      const company = row.company?.id ?? null;
      if (filters.companyId === NO_COMPANY ? Boolean(company) : company !== filters.companyId) return false;
    }
    if (filters.source && row.source !== filters.source) return false;
    if (filters.birthMonth && row.birthMonth !== Number(filters.birthMonth)) return false;
    if (filters.hasPhone && !row.phone) return false;
    if (filters.hasEmail && !row.email) return false;
    if (from !== null && new Date(row.createdAt).getTime() < from) return false;
    if (to !== null && new Date(row.createdAt).getTime() > to) return false;
    if (!matchesNextContact(row, filters.nextContact)) return false;
    if (!inTouchScope(row.lead, filters.touch)) return false;
    for (const [key, wanted] of custom) {
      if (String(row.lead.custom_data?.[key] ?? "") !== wanted) return false;
    }
    return true;
  });
}

/* --- Sorting -------------------------------------------------------------- */

export type SortKey = "name" | "amount" | "createdAt" | "nextContactAt" | "birthDate";
export type SortDir = "asc" | "desc";
/** `null` is a real third state: the header cycles asc → desc → unsorted. */
export type Sort = { key: SortKey; dir: SortDir } | null;

export function nextSort(current: Sort, key: SortKey): Sort {
  if (current?.key !== key) return { key, dir: "asc" };
  return current.dir === "asc" ? { key, dir: "desc" } : null;
}

/**
 * Sorts a copy, never the argument.
 *
 * Rows with nothing in the sorted column always sink to the bottom regardless of
 * direction — a list of clients whose top half is "не назначено" is not a useful
 * answer to "sort by next contact".
 */
export function sortRows(rows: readonly ClientRow[], sort: Sort): ClientRow[] {
  if (!sort) return [...rows];
  const sign = sort.dir === "asc" ? 1 : -1;

  const value = (row: ClientRow): string | number | null => {
    switch (sort.key) {
      case "name":
        return row.name.toLocaleLowerCase("ru-RU");
      case "amount":
        return row.amount;
      case "birthDate":
        // Month and day only: sorting people by birth year answers a different question.
        return row.birthDate ? row.birthDate.slice(5) : null;
      case "nextContactAt":
        return row.nextContactAt ? new Date(row.nextContactAt).getTime() : null;
      default:
        return new Date(row.createdAt).getTime();
    }
  };

  return [...rows].sort((a, b) => {
    const left = value(a);
    const right = value(b);
    if (left === null && right === null) return 0;
    if (left === null) return 1;
    if (right === null) return -1;
    if (typeof left === "string" && typeof right === "string") return sign * left.localeCompare(right, "ru");
    return sign * (Number(left) - Number(right));
  });
}

/* --- Formatting ---------------------------------------------------------- */

const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

export const MONTH_NAMES = [
  "Январь",
  "Февраль",
  "Март",
  "Апрель",
  "Май",
  "Июнь",
  "Июль",
  "Август",
  "Сентябрь",
  "Октябрь",
  "Ноябрь",
  "Декабрь",
];

/** "12 мар", or "12 мар 2024" once the year stops being obvious. */
export function formatDay(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return `${date.getDate()} ${MONTHS[date.getMonth()]}${sameYear ? "" : ` ${date.getFullYear()}`}`;
}

/** Birthdays always carry their year: the age is the point of showing one. */
export function formatBirthDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(date.getTime())) return "—";
  return `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

/**
 * "1 год", "32 года", "11 лет".
 *
 * Russian picks the noun form from the last digit, with the teens as an
 * exception — "21 год" but "11 лет" — so a single hardcoded "лет" is wrong for
 * roughly a third of a client list.
 */
export function formatAge(years: number): string {
  const teens = years % 100;
  const last = years % 10;
  const noun = teens >= 11 && teens <= 14 ? "лет" : last === 1 ? "год" : last >= 2 && last <= 4 ? "года" : "лет";
  return `${years} ${noun}`;
}

/** Whole years, the way an age is spoken. Null when there is no birth date. */
export function ageFrom(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const born = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(born.getTime())) return null;
  const today = new Date();
  let years = today.getFullYear() - born.getFullYear();
  const monthDelta = today.getMonth() - born.getMonth();
  if (monthDelta < 0 || (monthDelta === 0 && today.getDate() < born.getDate())) years -= 1;
  return years >= 0 && years < 130 ? years : null;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

/** Grouped thousands with the organization's own currency code appended. */
export function formatMoney(amount: number | null, currency: string): string {
  if (amount === null) return "—";
  const body = amount.toLocaleString("ru-RU", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  return currency ? `${body} ${currency}` : body;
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

/* --- Phone --------------------------------------------------------------- */

/**
 * Kazakh and Russian numbers to one stored shape, `+7XXXXXXXXXX`.
 *
 * `8 701…`, `7 701…`, `+7 (701) …` and `701…` are all the same number written
 * four ways, and `contacts` has a unique constraint on (organization, phone) —
 * so without this the same client can be created four times. Anything that is
 * not recognisably an 11-digit +7 number is returned trimmed but untouched:
 * guessing at a foreign number would corrupt it.
 */
export function normalizePhone(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  const digits = trimmed.replace(/\D/g, "");
  if (digits.length === 11 && (digits.startsWith("7") || digits.startsWith("8"))) {
    return `+7${digits.slice(1)}`;
  }
  if (digits.length === 10 && digits.startsWith("7")) return `+7${digits}`;
  return trimmed;
}

/** `+7 701 000 00 00` — display only; what is stored stays normalized. */
export function formatPhone(value: string): string {
  const digits = value.replace(/\D/g, "");
  if (!value.startsWith("+7") || digits.length !== 11) return value;
  const [, a, b, c, d] = digits.match(/^7(\d{3})(\d{3})(\d{2})(\d{2})$/) ?? [];
  return a ? `+7 ${a} ${b} ${c} ${d}` : value;
}

/* --- Export -------------------------------------------------------------- */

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
    "Сумма",
    "Валюта",
    "Ответственный",
    "Организация",
    "Источник",
    "Дата рождения",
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
      row.amount ?? "",
      row.currency,
      row.owner?.full_name ?? "",
      row.company?.name ?? "",
      row.source,
      row.birthDate ?? "",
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
