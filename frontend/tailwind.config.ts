import type { Config } from "tailwindcss";

export default {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  // The theme is an attribute stamped before first paint, not a media query:
  // the operator's choice has to beat the OS setting.
  darkMode: ["selector", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        // Landing palette — fixed hex, never themed.
        ink: "#101315",
        lime: "#C9FF47",
        fog: "#F3F4EF",
        // Workspace palette — variables so the theme flips at runtime.
        surface: "var(--surface)",
        panel: "var(--panel)",
        subtle: "var(--panel-subtle)",
        hovered: "var(--panel-hover)",
        line: "var(--line)",
        "line-strong": "var(--line-strong)",
        fg: "var(--fg)",
        heading: "var(--fg-heading)",
        muted: "var(--muted)",
        faint: "var(--faint)",
        "info-soft": "var(--info-soft)",
        "info-border": "var(--info-border)",
        scrim: "var(--scrim)",
        accent: "var(--accent)",
        "accent-soft": "var(--accent-soft)",
        "accent-border": "var(--accent-border)",
        selected: "var(--selected)",
        "selected-border": "var(--selected-border)",
        solid: "var(--solid)",
        "solid-hover": "var(--solid-hover)",
        "solid-fg": "var(--solid-fg)",
        danger: "var(--danger)",
        "danger-soft": "var(--danger-soft)",
        "danger-border": "var(--danger-border)",
        warn: "var(--warn)",
        "warn-soft": "var(--warn-soft)",
        "warn-border": "var(--warn-border)",
      },
      boxShadow: {
        panel: "var(--shadow-panel)",
        raised: "var(--shadow-raised)",
        pop: "var(--shadow-pop)",
      },
      transitionTimingFunction: {
        // Apple's sheet curve. Used for anything that changes position or size.
        spring: "cubic-bezier(.32,.72,0,1)",
      },
      fontFamily: {
        // The source design loads a display face but sets the system stack on
        // <html>; that stack is what actually renders, and it covers Cyrillic.
        sans: ["-apple-system", "BlinkMacSystemFont", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"],
      },
    },
  },
  plugins: [],
} satisfies Config;
