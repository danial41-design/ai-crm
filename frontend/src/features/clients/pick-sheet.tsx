"use client";

import { useState } from "react";
import { Button } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";

/**
 * Pick one option and apply it.
 *
 * Exists because a dropdown menu cannot nest: «Другое» needs to offer "change
 * the owner", and the answer to that is a list of people, not another menu. The
 * same component serves the owner and the stage choices, so neither grows its
 * own dialog.
 */
export function PickSheet({
  title,
  subtitle,
  options,
  initial = "",
  confirmLabel = "Применить",
  onClose,
  onPick,
}: {
  title: string;
  subtitle?: string;
  options: ReadonlyArray<{ value: string; label: string; hint?: string }>;
  initial?: string;
  confirmLabel?: string;
  onClose: () => void;
  onPick: (value: string) => void;
}) {
  const [value, setValue] = useState(initial);

  return (
    <Sheet
      title={title}
      subtitle={subtitle}
      className="sm:max-w-[440px]"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Отмена</Button>
          <Button variant="primary" disabled={value === ""} onClick={() => onPick(value)}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <ul role="radiogroup" aria-label={title} className="flex flex-col gap-1">
        {options.map((option) => (
          <li key={option.value}>
            <button
              type="button"
              role="radio"
              aria-checked={value === option.value}
              onClick={() => setValue(option.value)}
              className={`flex w-full items-center gap-3 rounded-[10px] border px-3 py-2.5 text-left transition-colors
                          ${value === option.value
                            ? "border-info-border bg-info-soft"
                            : "border-transparent hover:bg-panel-subtle"}`}
            >
              <span
                aria-hidden="true"
                className={`grid h-[18px] w-[18px] shrink-0 place-items-center rounded-full border transition-colors
                            ${value === option.value ? "border-[color:var(--solid)]" : "border-line-strong"}`}
              >
                {value === option.value && <span className="h-[9px] w-[9px] rounded-full bg-solid" />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13.5px] text-fg">{option.label}</span>
                {option.hint && <span className="block truncate text-[12px] text-faint">{option.hint}</span>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Sheet>
  );
}
