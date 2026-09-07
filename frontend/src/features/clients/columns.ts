"use client";

import { useCallback, useMemo, useSyncExternalStore } from "react";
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
/** The snapshot both the server and a storage-less browser see. */
const DEFAULT_SNAPSHOT = JSON.stringify(DEFAULTS);

const listeners = new Set<() => void>();

function announce() {
  for (const listener of listeners) listener();
}

/**
 * Subscribes to our own writes and to `storage`, which fires in *other* tabs —
 * so turning a column on in one tab updates the list in the next.
 */
function subscribe(onChange: () => void): () => void {
  listeners.add(onChange);
  window.addEventListener("storage", onChange);
  return () => {
    listeners.delete(onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** Returns the raw string, not a parsed array: the snapshot has to be reference
 *  stable between reads, and a fresh array every call would loop forever. */
function snapshot(): string {
  try {
    return window.localStorage.getItem(STORAGE_KEY) ?? DEFAULT_SNAPSHOT;
  } catch {
    return DEFAULT_SNAPSHOT;
  }
}

function parse(raw: string): ColumnKey[] {
  const known = new Set(COLUMNS.map((column) => column.key));
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return [...DEFAULTS];
    // Filtered against the current definitions so a column removed in a later
    // release cannot resurrect itself from an old browser's storage.
    return value.filter((key): key is ColumnKey => typeof key === "string" && known.has(key as ColumnKey));
  } catch {
    return [...DEFAULTS];
  }
}

/**
 * The visible column set, remembered per browser.
 *
 * There is no server-side UI-preferences store in this project, so this uses
 * `localStorage` — read through `useSyncExternalStore`, which is what lets the
 * server render the defaults and the browser adopt the stored choice on
 * hydration without a state update chasing the first paint.
 */
export function useColumns() {
  const raw = useSyncExternalStore(subscribe, snapshot, () => DEFAULT_SNAPSHOT);
  const visible = useMemo(() => parse(raw), [raw]);

  const write = useCallback((next: readonly ColumnKey[]) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {
      // A browser refusing storage still gets the change for this session.
    }
    announce();
  }, []);

  const toggle = useCallback(
    (key: ColumnKey, next: boolean) => {
      const current = parse(snapshot());
      // Rebuilt from COLUMNS so the stored order always matches the table's.
      write(
        next
          ? COLUMNS.filter((column) => column.key === key || current.includes(column.key)).map((column) => column.key)
          : current.filter((item) => item !== key),
      );
    },
    [write],
  );

  const reset = useCallback(() => {
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      /* nothing to clean up */
    }
    announce();
  }, []);

  return { visible, toggle, reset };
}
