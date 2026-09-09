"use client";

import { useColumnPreferences } from "@/lib/column-prefs";
import type { SortKey } from "./model";

/* ==========================================================================
   Which columns the teacher roster shows.

   The list is AlfaCRM's own «Настроить поля» set, because that is the one an
   operator moving across already knows. Every entry is backed by a field the
   API returns — `Квалификация`, `Фото` and `Дата приёма` were added to the
   teacher record for exactly this, rather than left as columns that could only
   ever print "—".

   `ФИО` is not in the list: it is the row's identity and always shown.
   ========================================================================== */

export type ColumnKey =
  | "id"
  | "photo"
  | "gender"
  | "birth"
  | "qualification"
  | "contacts"
  | "hired"
  | "note"
  | "branches"
  | "owner"
  | "status";

export type ColumnDef = {
  key: ColumnKey;
  label: string;
  /** Fixed width in the table. `Педагог` takes whatever is left. */
  width: number;
  sort?: SortKey;
};

/** Declaration order is render order; the picker and the table share it. */
export const COLUMNS: readonly ColumnDef[] = [
  { key: "id", label: "ID", width: 108 },
  { key: "photo", label: "Фото", width: 64 },
  { key: "gender", label: "Пол", width: 58 },
  { key: "birth", label: "Дата рождения", width: 118, sort: "birth_date" },
  { key: "qualification", label: "Квалификация", width: 150 },
  { key: "contacts", label: "Контакты", width: 172 },
  { key: "hired", label: "Дата приёма", width: 112, sort: "hired_at" },
  { key: "note", label: "Примечание", width: 170 },
  { key: "branches", label: "Филиалы", width: 130 },
  { key: "owner", label: "Ответственный менеджер", width: 150 },
  { key: "status", label: "Статус", width: 108, sort: "status" },
];

/** What a first-time user sees. */
const DEFAULTS: readonly ColumnKey[] = ["photo", "contacts", "gender", "birth", "owner", "status"];

const STORAGE_KEY = "iflow.teachers.columns.v1";
const ORDER = COLUMNS.map((column) => column.key);

export function useTeacherColumns() {
  return useColumnPreferences(STORAGE_KEY, ORDER, DEFAULTS);
}
