"use client";

import { useColumnPreferences } from "@/lib/column-prefs";
import type { SortKey } from "./model";

/* ==========================================================================
   Which columns the table shows.

   Every column here is backed by a field the API returns. There is deliberately
   no «Баланс» and no «Филиал»: this backend keeps no financial ledger and has no
   branch entity, and a column that could only ever print "—" is worse than an
   absent one. `Сумма` is the lead's own `estimated_value`, which is real.
   ========================================================================== */

export type ColumnKey =
  | "contacts"
  | "amount"
  | "status"
  | "owner"
  | "company"
  | "source"
  | "birth"
  | "created"
  | "last"
  | "next";

export type ColumnDef = {
  key: ColumnKey;
  label: string;
  /** Fixed width in the table. `Клиент` is the one column that takes the slack. */
  width: number;
  sort?: SortKey;
  align?: "right";
};

export const COLUMNS: readonly ColumnDef[] = [
  { key: "status", label: "Статус", width: 150 },
  { key: "contacts", label: "Контакты", width: 178 },
  { key: "amount", label: "Сумма", width: 116, sort: "amount", align: "right" },
  { key: "owner", label: "Ответственный", width: 140 },
  // Abbreviated: at 132px the full wording plus a sort chevron truncates in the
  // header itself, and a column header that ends in "…" tells you nothing.
  { key: "next", label: "След. контакт", width: 132, sort: "nextContactAt" },
  { key: "last", label: "Посл. контакт", width: 132 },
  { key: "birth", label: "Дата рождения", width: 126, sort: "birthDate" },
  { key: "company", label: "Организация", width: 150 },
  { key: "source", label: "Источник", width: 124 },
  { key: "created", label: "Дата создания", width: 120, sort: "createdAt" },
];

/** What a first-time user sees: the columns AlfaCRM's list led with, minus the
 *  ones this backend cannot fill. */
const DEFAULTS: readonly ColumnKey[] = ["status", "contacts", "amount", "owner", "next"];

const STORAGE_KEY = "iflow.clients.columns.v1";
const ORDER = COLUMNS.map((column) => column.key);

/** The visible column set, remembered per browser. */
export function useColumns() {
  return useColumnPreferences(STORAGE_KEY, ORDER, DEFAULTS);
}
