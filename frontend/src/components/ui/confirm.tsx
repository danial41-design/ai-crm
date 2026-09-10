"use client";

import { useState } from "react";
import { Button } from "./controls";
import { Sheet } from "./overlay";

/* ==========================================================================
   Подтверждение действия.

   `window.confirm` blocks the whole page on a dialog the product cannot style,
   cannot animate and cannot put a second sentence of context into — and on a
   phone it arrives as a browser chrome alert that looks like it came from
   somewhere else. This is the same question asked inside the application, on the
   surface every other dialog uses.

   It also carries the state a real confirmation needs: the button shows progress
   and refuses a second click, so a slow delete cannot be sent twice.
   ========================================================================== */

export type ConfirmRequest = {
  title: string;
  /** One or two sentences on what the action does, or what it cannot undo. */
  body?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Red confirm button, for anything that destroys or removes. */
  danger?: boolean;
  /** Resolved when the action finishes; the dialog stays up, showing progress,
   *  until it does, and stays open with the error if it throws. */
  onConfirm: () => Promise<void> | void;
};

export function ConfirmDialog({
  request,
  onClose,
}: {
  request: ConfirmRequest;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await request.onConfirm();
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось выполнить действие.");
      setBusy(false);
    }
  }

  return (
    <Sheet
      title={request.title}
      className="sm:max-w-[440px]"
      onClose={busy ? () => undefined : onClose}
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            {request.cancelLabel ?? "Отмена"}
          </Button>
          <Button
            variant={request.danger ? "danger" : "primary"}
            busy={busy}
            onClick={() => void run()}
          >
            {request.confirmLabel ?? "Подтвердить"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {request.body && <div className="text-[13.5px] leading-relaxed text-fg">{request.body}</div>}
        {error && (
          <p
            role="alert"
            className="rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger"
          >
            {error}
          </p>
        )}
      </div>
    </Sheet>
  );
}

/**
 * The hook side: `ask({...})` opens the dialog, `dialog` renders it.
 *
 * Kept as a pair rather than an imperative promise API so the dialog lives in
 * the caller's own tree — a portal owned by a singleton would lose the section's
 * toast and error surfaces when the screen unmounts mid-request.
 */
export function useConfirm() {
  const [request, setRequest] = useState<ConfirmRequest | null>(null);
  return {
    ask: setRequest,
    dialog: request ? (
      <ConfirmDialog request={request} onClose={() => setRequest(null)} />
    ) : null,
  };
}
