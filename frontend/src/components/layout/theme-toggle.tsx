"use client";

import { Moon, Sun } from "lucide-react";

/**
 * Deliberately stateless. The theme lives on `<html data-theme>`, stamped by the
 * bootstrap script before first paint; both icons are rendered and CSS reveals
 * the right one. Mirroring that attribute into React state would only buy a
 * hydration mismatch and a cascading render.
 */
export function ThemeToggle() {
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
      className="theme-toggle grid h-[34px] w-[34px] shrink-0 place-items-center rounded-[10px] border border-line bg-subtle text-heading transition-colors hover:border-line-strong"
    >
      <Sun size={16} className="icon-sun" />
      <Moon size={16} className="icon-moon" />
    </button>
  );
}
