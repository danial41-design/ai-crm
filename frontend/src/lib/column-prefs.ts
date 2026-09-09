"use client";

import { useCallback, useMemo, useSyncExternalStore } from "react";

/* ==========================================================================
   Which columns a table shows, remembered per browser.

   Two sections offer «Настроить поля» — clients and teachers — and both need
   the same three things: survive a reload, stay in the table's own column order,
   and never resurrect a column a later release removed. Keeping the mechanism
   here means the two cannot drift; each section still owns its column list.

   There is no server-side UI-preferences store in this project, so this is
   `localStorage`, read through `useSyncExternalStore` — which is what lets the
   server render the defaults and the browser adopt the stored choice on
   hydration without a state update chasing the first paint.
   ========================================================================== */

const listeners = new Map<string, Set<() => void>>();

function announce(storageKey: string) {
  for (const listener of listeners.get(storageKey) ?? []) listener();
}

function read(storageKey: string, fallback: string): string {
  try {
    return window.localStorage.getItem(storageKey) ?? fallback;
  } catch {
    // A private window or blocked site data: the defaults still render.
    return fallback;
  }
}

export type ColumnPreferences<Key extends string> = {
  /** Visible columns, always in `order`. */
  visible: Key[];
  toggle: (key: Key, next: boolean) => void;
  reset: () => void;
};

/**
 * @param storageKey  Unique per table; versioned by the caller.
 * @param order       Every column key, in the order the table renders them.
 * @param defaults    What a first-time user sees.
 */
export function useColumnPreferences<Key extends string>(
  storageKey: string,
  order: readonly Key[],
  defaults: readonly Key[],
): ColumnPreferences<Key> {
  const fallback = useMemo(() => JSON.stringify(defaults), [defaults]);

  const subscribe = useCallback(
    (onChange: () => void) => {
      // Our own writes, plus `storage`, which fires in *other* tabs — so turning
      // a column on in one tab updates the table in the next.
      const set = listeners.get(storageKey) ?? new Set();
      set.add(onChange);
      listeners.set(storageKey, set);
      window.addEventListener("storage", onChange);
      return () => {
        set.delete(onChange);
        window.removeEventListener("storage", onChange);
      };
    },
    [storageKey],
  );

  // The snapshot is the raw string, not a parsed array: it has to be reference
  // stable between reads, and a fresh array every call would loop forever.
  const raw = useSyncExternalStore(
    subscribe,
    () => read(storageKey, fallback),
    () => fallback,
  );

  const parse = useCallback(
    (value: string): Key[] => {
      const known = new Set<string>(order);
      try {
        const parsed: unknown = JSON.parse(value);
        if (!Array.isArray(parsed)) return [...defaults];
        const chosen = new Set(parsed.filter((key): key is Key => typeof key === "string" && known.has(key)));
        // Rebuilt from `order` so the stored set can never put the table's
        // columns in an order the table does not render.
        return order.filter((key) => chosen.has(key));
      } catch {
        return [...defaults];
      }
    },
    [order, defaults],
  );

  const visible = useMemo(() => parse(raw), [parse, raw]);

  const toggle = useCallback(
    (key: Key, next: boolean) => {
      const current = new Set(parse(read(storageKey, fallback)));
      if (next) current.add(key);
      else current.delete(key);
      try {
        window.localStorage.setItem(storageKey, JSON.stringify(order.filter((item) => current.has(item))));
      } catch {
        // A browser that refuses site data keeps the defaults: the toggle has no
        // effect rather than showing a choice that would vanish on reload.
      }
      announce(storageKey);
    },
    [storageKey, order, fallback, parse],
  );

  const reset = useCallback(() => {
    try {
      window.localStorage.removeItem(storageKey);
    } catch {
      /* nothing to clean up */
    }
    announce(storageKey);
  }, [storageKey]);

  return { visible, toggle, reset };
}
