"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

export const PAGE_SIZES = [20, 50, 100] as const;

/**
 * Page numbers with a single gap on each side: 1 … 4 5 6 … 13.
 *
 * Always the same number of slots, so the control does not reflow as you page
 * through it.
 */
function pageList(current: number, total: number): Array<number | "gap"> {
  if (total <= 7) return Array.from({ length: total }, (_, index) => index + 1);
  const pages = new Set([1, total, current, current - 1, current + 1]);
  if (current <= 3) [2, 3, 4].forEach((page) => pages.add(page));
  if (current >= total - 2) [total - 3, total - 2, total - 1].forEach((page) => pages.add(page));

  const ordered = [...pages].filter((page) => page >= 1 && page <= total).sort((a, b) => a - b);
  const result: Array<number | "gap"> = [];
  for (const [index, page] of ordered.entries()) {
    if (index > 0 && page - ordered[index - 1] > 1) result.push("gap");
    result.push(page);
  }
  return result;
}

const STEP =
  "grid h-[30px] min-w-[30px] place-items-center rounded-[8px] border border-line bg-panel px-2 text-[12.5px] " +
  "text-fg transition-colors hover:bg-panel-hover disabled:cursor-not-allowed disabled:opacity-40";

export function ClientsPagination({
  page,
  pageSize,
  total,
  onPage,
  onPageSize,
}: {
  /** 1-based. */
  page: number;
  pageSize: number;
  total: number;
  onPage: (next: number) => void;
  onPageSize: (next: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="text-[12.5px] text-muted">
        {total === 0 ? "Нет записей" : `Показано ${from}–${to} из ${total}`}
      </p>

      <div className="flex items-center gap-3">
        <label className="flex items-center gap-2 text-[12.5px] text-muted">
          <span className="hidden sm:inline">На странице</span>
          <select
            value={pageSize}
            onChange={(event) => onPageSize(Number(event.target.value))}
            aria-label="Записей на странице"
            className="h-[30px] rounded-[8px] border border-line bg-panel px-2 text-[12.5px] text-fg outline-none transition-colors hover:bg-panel-hover"
          >
            {PAGE_SIZES.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </label>

        {pages > 1 && (
          <nav aria-label="Страницы" className="flex items-center gap-1">
            <button type="button" className={STEP} disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Предыдущая страница">
              <ChevronLeft size={15} strokeWidth={2} />
            </button>
            {pageList(page, pages).map((item, index) =>
              item === "gap" ? (
                <span key={`gap-${index}`} aria-hidden="true" className="px-1 text-[12.5px] text-faint">
                  …
                </span>
              ) : (
                <button
                  key={item}
                  type="button"
                  onClick={() => onPage(item)}
                  aria-label={`Страница ${item}`}
                  aria-current={item === page ? "page" : undefined}
                  className={`grid h-[30px] min-w-[30px] place-items-center rounded-[8px] border px-2 text-[12.5px] transition-colors
                              ${item === page
                                ? "border-info-border bg-info-soft font-medium text-solid"
                                : "border-line bg-panel text-fg hover:bg-panel-hover"}`}
                >
                  {item}
                </button>
              ),
            )}
            <button type="button" className={STEP} disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Следующая страница">
              <ChevronRight size={15} strokeWidth={2} />
            </button>
          </nav>
        )}
      </div>
    </div>
  );
}
