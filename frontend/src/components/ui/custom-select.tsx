"use client";

import { ChevronDown, Check } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export type SelectOption = { value: string; label: string };

const ACTION_OPTIONS: SelectOption[] = [
  { value: "reply", label: "Ответить" },
  { value: "send_template", label: "Отправить шаблон" },
  { value: "silent", label: "Не отвечать сейчас" },
  { value: "reply_stop", label: "Ответить и выключить ИИ" },
  { value: "stop", label: "Выключить ИИ без ответа" },
  { value: "handoff", label: "Передать человеку" },
];

/**
 * The action ids stay aligned with the backend rule schema. Consumers can
 * restrict the list for safety events without duplicating visual select code.
 */
export function ActionSelect({
  value,
  onChange,
  allowedActions,
  disabled,
}: {
  value: string;
  onChange: (value: string) => void;
  allowedActions?: string[];
  disabled?: boolean;
}) {
  return (
    <CustomSelect
      value={value}
      onChange={onChange}
      disabled={disabled}
      options={allowedActions
        ? ACTION_OPTIONS.filter((option) => allowedActions.includes(option.value))
        : ACTION_OPTIONS}
    />
  );
}

export function CustomSelect({
  value,
  onChange,
  options,
  disabled,
  placeholder,
  className = "",
}: {
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  disabled?: boolean;
  placeholder?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const selected = options.find((opt) => opt.value === value);
  const label = selected?.label ?? placeholder ?? "Выберите…";

  useEffect(() => {
    function close(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    if (open) document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div ref={ref} className={`relative ${className}`}>
      <button
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        title={label}
        onClick={() => setOpen(!open)}
        className={`flex w-full items-center justify-between gap-2 rounded-lg border border-line bg-subtle px-3 py-2 text-left text-[13px] outline-none transition-colors
          ${disabled ? "opacity-50 cursor-not-allowed" : "hover:border-line-strong focus:border-accent focus:ring-1 focus:ring-accent-soft cursor-pointer"}
          ${!selected ? "text-muted" : "text-fg"}`}
      >
        <span className="min-w-0 whitespace-normal break-words">{label}</span>
        <ChevronDown
          size={14}
          className={`shrink-0 text-muted transition-transform duration-150 ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && (
        <ul
          className="custom-scrollbar absolute left-0 right-0 z-50 mt-1 max-h-[220px] overflow-y-auto rounded-xl border border-line bg-panel py-1 shadow-raised"
          role="listbox"
        >
          {options.map((opt) => {
            const active = opt.value === value;
            return (
          <li
            key={opt.value}
            role="option"
            aria-selected={active}
          >
            <button
              type="button"
              onClick={() => {
                onChange(opt.value);
                setOpen(false);
              }}
              className={`flex w-full items-center gap-2 px-3 py-2 text-left text-[13px] transition-colors
                ${active
                  ? "bg-accent-soft font-medium text-accent"
                  : "text-fg hover:bg-hovered"
                }`}
            >
              {active && <Check size={14} className="shrink-0" />}
              <span className={active ? "" : "pl-[22px]"}>{opt.label}</span>
            </button>
          </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
