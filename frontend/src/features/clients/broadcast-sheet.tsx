"use client";

import { useState } from "react";
import { Button, FIELD, Field, Pill } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { OutreachStaged, PendingAction } from "@/lib/contracts";
import type { ClientRow } from "./model";

/**
 * Рассылка.
 *
 * There is no bulk-send endpoint in this backend and inventing one in the
 * client would mean bypassing the review every outbound message goes through.
 * So this stages the message per client on `POST /outreach/send` — the same
 * route the AI draft uses — and hands the resulting pending actions back to be
 * confirmed one at a time. Nothing leaves the system until each is approved.
 */
export function BroadcastSheet({
  rows,
  onClose,
  onStaged,
}: {
  rows: readonly ClientRow[];
  onClose: () => void;
  onStaged: (actions: PendingAction[]) => void;
}) {
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [failed, setFailed] = useState<string[]>([]);

  const reachable = rows.filter((row) => row.contact && (row.phone || row.contact?.whatsapp));
  const unreachable = rows.length - reachable.length;

  async function send() {
    const text = body.trim();
    if (!text || reachable.length === 0 || busy) return;
    setBusy(true);
    setError("");
    setFailed([]);

    const staged: PendingAction[] = [];
    const problems: string[] = [];
    for (const row of reachable) {
      try {
        const result = await api<OutreachStaged>("/outreach/send", {
          method: "POST",
          body: JSON.stringify({
            contact_id: row.contact!.id,
            body: text,
            attachment_ids: [],
            idempotency_key: crypto.randomUUID(),
          }),
        });
        if (result.pending_action_id && result.expected_version !== null) {
          staged.push({
            id: result.pending_action_id,
            version: result.expected_version ?? 0,
            toolKey: "send_client_message",
            preview: result.preview ?? {},
            warnings: result.warnings,
            expiresAt: result.expires_at ?? undefined,
          });
        }
      } catch (reason) {
        problems.push(`${row.name}: ${reason instanceof Error ? reason.message : "не удалось"}`);
      }
    }

    setBusy(false);
    setFailed(problems);
    if (staged.length > 0) {
      onStaged(staged);
    } else if (problems.length > 0) {
      setError("Ни одно сообщение не удалось подготовить.");
    }
  }

  return (
    <Sheet
      title="Рассылка"
      subtitle="Один текст, отдельное подтверждение по каждому клиенту."
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Отмена</Button>
          <Button variant="primary" busy={busy} disabled={!body.trim() || reachable.length === 0} onClick={() => void send()}>
            Подготовить {reachable.length}
          </Button>
        </>
      }
    >
      <div className="space-y-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone="info">Получателей: {reachable.length}</Pill>
          {unreachable > 0 && <Pill tone="quiet">Без канала связи: {unreachable}</Pill>}
        </div>

        <Field
          label="Сообщение"
          hint="Отправляется в WhatsApp через подключённую интеграцию. Каждое сообщение попадает в очередь подтверждения — ничего не уходит автоматически."
        >
          <textarea
            value={body}
            onChange={(event) => setBody(event.target.value)}
            rows={6}
            maxLength={4000}
            autoFocus
            placeholder="Здравствуйте! …"
            className={`${FIELD} resize-y`}
          />
        </Field>

        <details className="rounded-[12px] border border-line bg-panel-subtle px-3 py-2">
          <summary className="cursor-pointer text-[12.5px] text-muted">Кому уйдёт ({reachable.length})</summary>
          <ul className="mt-2 space-y-1">
            {reachable.map((row) => (
              <li key={row.id} className="flex items-center justify-between gap-3 text-[12.5px]">
                <span className="min-w-0 truncate text-fg">{row.name}</span>
                <span className="shrink-0 text-muted">{row.phone || row.contact?.whatsapp}</span>
              </li>
            ))}
          </ul>
        </details>

        {failed.length > 0 && (
          <div role="alert" className="rounded-[10px] border border-warn-border bg-warn-soft p-3 text-[12.5px] text-warn">
            <b className="block font-semibold">Не подготовлено: {failed.length}</b>
            <ul className="mt-1 space-y-0.5">
              {failed.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
        {error && (
          <p role="alert" className="rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
            {error}
          </p>
        )}
      </div>
    </Sheet>
  );
}
