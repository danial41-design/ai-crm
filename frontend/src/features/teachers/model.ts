import type { PillTone } from "@/components/ui/controls";
import type { TeacherContactKind, TeacherStatus } from "@/lib/contracts";

/* ==========================================================================
   Teachers: the vocabulary the screen and the API agree on.

   Every value here maps to something `GET /teachers` actually accepts, so a
   control on screen can never ask for a filter the server will ignore.
   ========================================================================== */

export const STATUSES: ReadonlyArray<{ value: TeacherStatus; label: string; tone: PillTone }> = [
  { value: "ACTIVE", label: "Активен", tone: "success" },
  { value: "INACTIVE", label: "Неактивен", tone: "neutral" },
  { value: "ARCHIVED", label: "Архивный", tone: "quiet" },
];

export function statusOf(status: TeacherStatus): { label: string; tone: PillTone } {
  return STATUSES.find((item) => item.value === status) ?? { label: status, tone: "neutral" };
}

export const GENDERS: ReadonlyArray<{ value: string; label: string; short: string }> = [
  { value: "male", label: "Мужской", short: "М" },
  { value: "female", label: "Женский", short: "Ж" },
];

export function genderShort(gender: string | null): string {
  return GENDERS.find((item) => item.value === gender)?.short ?? "—";
}

export const CONTACT_KINDS: ReadonlyArray<{
  value: TeacherContactKind;
  label: string;
  type: string;
  placeholder: string;
}> = [
  { value: "mobile", label: "Мобильный", type: "tel", placeholder: "+7 777 123 45 67" },
  { value: "whatsapp", label: "WhatsApp", type: "tel", placeholder: "+7 777 123 45 67" },
  { value: "work", label: "Рабочий телефон", type: "tel", placeholder: "+7 727 000 00 00" },
  { value: "email", label: "Email", type: "email", placeholder: "name@example.com" },
  { value: "telegram", label: "Telegram", type: "text", placeholder: "@username" },
];

/** The kinds that count as "reachable by phone" — matches the server's `has_phone`. */
const PHONE_KINDS = new Set<TeacherContactKind>(["mobile", "whatsapp", "work"]);

export function isPhone(kind: TeacherContactKind): boolean {
  return PHONE_KINDS.has(kind);
}

export function contactLabel(kind: TeacherContactKind): string {
  return CONTACT_KINDS.find((item) => item.value === kind)?.label ?? kind;
}

/* --- Quick filters --------------------------------------------------------- */

export type QuickFilter = "current" | "mine" | "archived" | "all";

export const QUICK_FILTERS: ReadonlyArray<{ value: QuickFilter; label: string }> = [
  { value: "current", label: "Текущие" },
  { value: "mine", label: "Я — ответственный" },
  { value: "archived", label: "Архивные" },
  { value: "all", label: "Все" },
];

/* --- Advanced filters ------------------------------------------------------ */

export type TeacherFilters = {
  name: string;
  gender: string;
  branchId: string;
  managerId: string;
  status: string;
  bornFrom: string;
  bornTo: string;
  hasPhone: boolean;
};

export const EMPTY_FILTERS: TeacherFilters = {
  name: "",
  gender: "",
  branchId: "",
  managerId: "",
  status: "",
  bornFrom: "",
  bornTo: "",
  hasPhone: false,
};

export function countActiveFilters(filters: TeacherFilters): number {
  return (
    (filters.name ? 1 : 0) +
    (filters.gender ? 1 : 0) +
    (filters.branchId ? 1 : 0) +
    (filters.managerId ? 1 : 0) +
    (filters.status ? 1 : 0) +
    (filters.bornFrom ? 1 : 0) +
    (filters.bornTo ? 1 : 0) +
    (filters.hasPhone ? 1 : 0)
  );
}

/* --- Sorting --------------------------------------------------------------- */

export type SortKey = "full_name" | "birth_date" | "created_at" | "hired_at" | "status";
export type Sort = { key: SortKey; dir: "asc" | "desc" } | null;

/** asc → desc → unsorted, the same cycle the clients table uses. */
export function nextSort(current: Sort, key: SortKey): Sort {
  if (current?.key !== key) return { key, dir: "asc" };
  return current.dir === "asc" ? { key, dir: "desc" } : null;
}

/* --- Colours --------------------------------------------------------------- */

/** A small, deliberately distinguishable set. Anything else goes through the
 *  custom picker, which stores the same hex. */
export const COLOR_SWATCHES: ReadonlyArray<{ hex: string; label: string }> = [
  { hex: "#0071E3", label: "Синий" },
  { hex: "#30A14E", label: "Зелёный" },
  { hex: "#7C3AED", label: "Фиолетовый" },
  { hex: "#E8710A", label: "Оранжевый" },
  { hex: "#DB2777", label: "Розовый" },
  { hex: "#0F9B9B", label: "Бирюзовый" },
];

/* --- Formatting ------------------------------------------------------------ */

const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(`${iso.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(date.getTime())) return "—";
  return `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

/** "1 год", "32 года", "11 лет" — Russian picks the noun from the last digit. */
export function formatAge(years: number): string {
  const teens = years % 100;
  const last = years % 10;
  const noun = teens >= 11 && teens <= 14 ? "лет" : last === 1 ? "год" : last >= 2 && last <= 4 ? "года" : "лет";
  return `${years} ${noun}`;
}

export function ageFrom(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const born = new Date(`${iso.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(born.getTime())) return null;
  const today = new Date();
  let years = today.getFullYear() - born.getFullYear();
  const monthDelta = today.getMonth() - born.getMonth();
  if (monthDelta < 0 || (monthDelta === 0 && today.getDate() < born.getDate())) years -= 1;
  return years >= 0 && years < 130 ? years : null;
}

/** "3 педагога" — the count beside a bulk action has to read naturally. */
export function pluralTeachers(count: number): string {
  const teens = count % 100;
  const last = count % 10;
  if (teens >= 11 && teens <= 14) return `${count} педагогов`;
  if (last === 1) return `${count} педагог`;
  if (last >= 2 && last <= 4) return `${count} педагога`;
  return `${count} педагогов`;
}
