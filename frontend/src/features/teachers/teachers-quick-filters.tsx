"use client";

import { QUICK_FILTERS, type QuickFilter } from "./model";

/**
 * The chip row above the roster.
 *
 * A scrolling strip rather than a wrapping block: four chips would otherwise
 * take two lines on a phone and push the list below the fold. No counts here —
 * each chip is a different server query, and fetching four totals to label them
 * would cost four requests to answer a question nobody asked yet.
 */
export function TeachersQuickFilters({
  value,
  onChange,
}: {
  value: QuickFilter;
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
            className={`inline-flex h-[32px] shrink-0 items-center whitespace-nowrap rounded-full border px-3.5
                        text-[12.5px] font-medium transition-colors duration-150
                        ${active
                          ? "border-transparent bg-fg text-panel"
                          : "border-line bg-panel text-muted hover:bg-panel-hover hover:text-fg"}`}
          >
            {chip.label}
          </button>
        );
      })}
    </div>
  );
}
