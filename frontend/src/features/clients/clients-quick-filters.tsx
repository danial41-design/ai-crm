"use client";

import { QUICK_FILTERS, type QuickFilter } from "./model";

/**
 * The chip row above the table.
 *
 * A horizontally scrolling strip rather than a wrapping block: on a phone six
 * chips would otherwise take three lines and push the list below the fold. The
 * count beside each label is live, so a chip that would empty the table says so
 * before it is tapped.
 */
export function ClientsQuickFilters({
  value,
  counts,
  onChange,
}: {
  value: QuickFilter;
  counts: Record<QuickFilter, number>;
  onChange: (next: QuickFilter) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label="Быстрые фильтры"
      className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      {QUICK_FILTERS.map((chip) => {
        const active = chip.value === value;
        return (
          <button
            key={chip.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(chip.value)}
            className={`inline-flex h-[32px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3
                        text-[12.5px] font-medium transition-colors duration-150
                        ${active
                          ? "border-transparent bg-fg text-panel"
                          : "border-line bg-panel text-muted hover:bg-panel-hover hover:text-fg"}`}
          >
            {chip.label}
            <span className={`tabular-nums text-[11.5px] ${active ? "opacity-70" : "text-faint"}`}>
              {counts[chip.value]}
            </span>
          </button>
        );
      })}
    </div>
  );
}
