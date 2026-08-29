"use client";

import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

/**
 * False during server render and the first client render, true once hydrated.
 *
 * Interactive controls whose only behaviour lives in a React handler are useless
 * before hydration: a click that arrives early falls through to the browser's own
 * default (for a form, a native submit), which silently does the wrong thing.
 * Reading hydration from an external store keeps that out of an effect, so there is
 * no cascading render and no mismatch warning.
 */
export function useHydrated(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
}
