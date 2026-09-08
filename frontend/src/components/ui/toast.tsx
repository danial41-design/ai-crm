"use client";

import { Check, TriangleAlert, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

/* ==========================================================================
   A transient confirmation.

   Deliberately small: one message at a time, dismissed on its own. It exists so
   a save that closed its dialog still says it worked — without it the only proof
   is a row appearing somewhere the operator may not be looking.
   ========================================================================== */

export type ToastTone = "success" | "danger";
export type ToastMessage = { tone: ToastTone; text: string } | null;

const LIFETIME = 4000;

export function useToast() {
  const [toast, setToast] = useState<ToastMessage>(null);
  const show = useCallback((tone: ToastTone, text: string) => setToast({ tone, text }), []);
  const dismiss = useCallback(() => setToast(null), []);
  return { toast, show, dismiss };
}

export function Toast({ toast, onDismiss }: { toast: ToastMessage; onDismiss: () => void }) {
  useEffect(() => {
    if (!toast) return;
    // Keyed on the text so a second, different message restarts the clock rather
    // than inheriting what was left of the first one's.
    const timer = window.setTimeout(onDismiss, LIFETIME);
    return () => window.clearTimeout(timer);
  }, [toast, onDismiss]);

  if (!toast) return null;
  const success = toast.tone === "success";

  return (
    <div
      // `polite` rather than `assertive`: a confirmation should not interrupt a
      // screen reader mid-sentence.
      role="status"
      aria-live="polite"
      className="ap-rise ap-safe-b pointer-events-none fixed inset-x-0 bottom-0 z-[90] flex justify-center px-3 pb-4"
    >
      <div
        className={`ap-blur pointer-events-auto flex max-w-full items-center gap-2.5 rounded-[14px] border px-3.5 py-2.5 shadow-raised
                    ${success ? "border-accent-border" : "border-danger-border"}`}
      >
        <span
          aria-hidden="true"
          className={`grid h-[22px] w-[22px] shrink-0 place-items-center rounded-full
                      ${success ? "bg-accent-soft text-accent" : "bg-danger-soft text-danger"}`}
        >
          {success ? <Check size={14} strokeWidth={2.6} /> : <TriangleAlert size={13} strokeWidth={2.2} />}
        </span>
        <span className="min-w-0 text-[13px] text-fg">{toast.text}</span>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Закрыть уведомление"
          className="-mr-1 grid h-7 w-7 shrink-0 place-items-center rounded-[8px] text-muted transition-colors hover:bg-panel-hover hover:text-fg"
        >
          <X size={15} strokeWidth={2} />
        </button>
      </div>
    </div>
  );
}
