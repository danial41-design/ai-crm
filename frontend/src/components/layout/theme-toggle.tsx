"use client";

import { useEffect } from "react";
import { Moon, Sun } from "lucide-react";

/**
 * The saved preference is read only after hydration. Next 16 no longer permits
 * executable script tags from a React layout, and rendering an identical light
 * fallback on the server prevents a server/client tree mismatch.
 */
export function ThemeToggle() {
  useEffect(() => {
    try {
      const saved = localStorage.getItem("onaicode_theme");
      document.documentElement.dataset.theme = saved === "dark" ? "dark" : "light";
    } catch {
      document.documentElement.dataset.theme = "light";
    }
  }, []);

  function toggle() {
    const root = document.documentElement;
    const next = root.dataset.theme === "light" ? "dark" : "light";
    root.dataset.theme = next;
    try {
      localStorage.setItem("onaicode_theme", next);
    } catch {
      // Private-mode storage is unavailable; the theme still applies for this session.
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label="Переключить тему"
      title="Переключить тему"
      className="theme-toggle grid h-[34px] w-[34px] shrink-0 place-items-center rounded-[10px] border border-line bg-panel-subtle text-fg transition-colors hover:bg-panel-hover hover:text-heading"
    >
      <Sun size={16} strokeWidth={1.8} className="icon-sun" />
      <Moon size={16} strokeWidth={1.8} className="icon-moon" />
    </button>
  );
}
