"use client";

import {
  AlertTriangle,
  Bot,
  FileText,
  Loader2,
  Paperclip,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { DraftAttachment, MessageDraft, OutreachStaged } from "@/lib/contracts";

const FIELD =
  "w-full rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none placeholder:text-muted focus:border-line-strong";

const STATE_LABEL: Record<string, string> = {
  NEW: "Первое сообщение",
  REPLY: "Клиент ждёт ответа",
  AWAITING: "Клиент ещё не ответил",
};

function size(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

function AttachmentRow({
  attachment,
  checked,
  onToggle,
}: {
  attachment: DraftAttachment;
  checked: boolean;
  onToggle: () => void;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-line p-3 hover:bg-hovered">
      <input
        type="checkbox"
        checked={checked}
        onChange={onToggle}
        className="mt-0.5 h-4 w-4 shrink-0 rounded border-line accent-[var(--accent)]"
      />
      <FileText size={15} className="mt-0.5 shrink-0 text-muted" />
      <span className="min-w-0 flex-1">
        <b className="block truncate text-[12px] font-semibold text-heading">
          {attachment.title}
        </b>
        <span className="block truncate text-[11px] text-muted">
          {attachment.file_name} · {size(attachment.byte_size)}
        </span>
        <span className="mt-0.5 block text-[11px] leading-relaxed text-muted">
          {attachment.reason}
        </span>
      </span>
    </label>
  );
}

/**
 * Prepare a client message with the AI, then send it only on an explicit click.
 *
 * The dialog never sends on its own — not on open, not on regenerate, not on close.
 * Sending is two calls: `/outreach/send` stages a pending action the server previews
 * and revalidates, and `/pending-actions/{id}/decision` confirms it. The manager sees
 * one dialog; the server still gets its full confirmation protocol, including a
 * single-use claim so a double click cannot send twice.
 */
export function AiDraftDialog({
  contactId,
  contactName,
  leadId,
  onClose,
  onSent,
}: {
  contactId: string;
  contactName: string;
  leadId?: string;
  onClose: () => void;
  onSent: () => void;
}) {
  const [draft, setDraft] = useState<MessageDraft | null>(null);
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [instruction, setInstruction] = useState("");
  const [followUp, setFollowUp] = useState(false);
  // Starts true: the dialog opens straight into its first generation, and the request
  // below must not set this synchronously inside the effect.
  const [generating, setGenerating] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const request = useCallback(
    (options: { instruction?: string; followUp?: boolean }) =>
      api<MessageDraft>("/outreach/draft", {
        method: "POST",
        body: JSON.stringify({
          contact_id: contactId,
          lead_id: leadId ?? null,
          instruction: options.instruction?.trim() || null,
          follow_up: options.followUp ?? false,
        }),
      }),
    [contactId, leadId],
  );

  const apply = useCallback((result: MessageDraft) => {
    setDraft(result);
    setText(result.message);
    // Pre-selected, but every attachment stays unticked-able: the manager decides what
    // actually goes out, not the model.
    setSelected(result.attachments.map((item) => item.id));
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const result = await request({});
        if (!cancelled) apply(result);
      } catch (reason) {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : "Сгенерировать не удалось.");
        }
      } finally {
        // A dialog closed mid-generation must not write back into an unmounted tree.
        if (!cancelled) setGenerating(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [request, apply]);

  async function regenerate() {
    if (generating || sending) return;
    setGenerating(true);
    setError("");
    try {
      apply(await request({ instruction, followUp }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сгенерировать не удалось.");
    } finally {
      setGenerating(false);
    }
  }

  async function send() {
    const body = text.trim();
    if (!body || sending) return;
    setSending(true);
    setError("");
    try {
      const staged = await api<OutreachStaged>("/outreach/send", {
        method: "POST",
        body: JSON.stringify({
          contact_id: contactId,
          body,
          attachment_ids: selected,
          // A retry after a dropped connection collapses onto the same pending action
          // instead of sending the message a second time.
          idempotency_key: `${contactId}-${body.length}-${selected.join("-")}`.slice(0, 120),
        }),
      });
      if (!staged.pending_action_id || staged.expected_version === null) {
        throw new Error("Сервер не подтвердил отправку.");
      }
      await api(`/pending-actions/${staged.pending_action_id}/decision`, {
        method: "POST",
        body: JSON.stringify({
          decision: "CONFIRM",
          expected_version: staged.expected_version,
        }),
      });
      onSent();
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Отправить не удалось.");
    } finally {
      setSending(false);
    }
  }

  const attachments = draft?.attachments ?? [];

  return (
    <div className="fixed inset-0 z-[80] grid place-items-center bg-black/45 p-4" role="presentation" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Сообщение, подготовленное ИИ"
        onClick={(event) => event.stopPropagation()}
        className="flex max-h-full w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-raised"
      >
        <header className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <h2 className="flex items-center gap-2 text-[15px] font-bold text-heading">
              <Sparkles size={16} className="text-accent" />
              Сообщение для {contactName}
            </h2>
            <p className="mt-1 text-[11px] text-muted">
              {draft ? STATE_LABEL[draft.conversation_state] : "Готовим черновик…"} · ничего не
              отправляется без вашего подтверждения
            </p>
          </div>
          <button
            type="button"
            aria-label="Закрыть"
            onClick={onClose}
            className="shrink-0 rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
          >
            <X size={17} />
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-5">
          {generating && !draft ? (
            <p className="flex items-center justify-center gap-2 py-12 text-[12px] text-muted">
              <Loader2 className="animate-spin" size={15} />
              ИИ читает переписку и базу знаний…
            </p>
          ) : (
            <>
              {draft?.warning && (
                <p className="flex items-start gap-2 rounded-xl border border-warn-border bg-warn-soft p-3 text-[12px] leading-relaxed text-warn">
                  <AlertTriangle size={14} className="mt-0.5 shrink-0" />
                  {draft.warning}
                </p>
              )}

              <label className="block">
                <span className="mb-1.5 block text-[11px] font-semibold text-muted">
                  Текст сообщения
                </span>
                <textarea
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                  rows={7}
                  maxLength={4000}
                  aria-label="Текст сообщения"
                  placeholder="ИИ не предложил текста — напишите сами"
                  className={`${FIELD} resize-y`}
                />
              </label>

              {draft?.reason && (
                <p className="flex items-start gap-2 rounded-xl bg-subtle p-3 text-[11px] leading-relaxed text-muted">
                  <Bot size={13} className="mt-0.5 shrink-0" />
                  {draft.reason}
                </p>
              )}

              {attachments.length > 0 && (
                <div>
                  <span className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-muted">
                    <Paperclip size={12} />
                    Предлагаемые вложения
                  </span>
                  <div className="space-y-2">
                    {attachments.map((attachment) => (
                      <AttachmentRow
                        key={attachment.id}
                        attachment={attachment}
                        checked={selected.includes(attachment.id)}
                        onToggle={() =>
                          setSelected((current) =>
                            current.includes(attachment.id)
                              ? current.filter((item) => item !== attachment.id)
                              : [...current, attachment.id],
                          )
                        }
                      />
                    ))}
                  </div>
                </div>
              )}

              <label className="block">
                <span className="mb-1.5 block text-[11px] font-semibold text-muted">
                  Пожелание для перегенерации
                </span>
                <input
                  value={instruction}
                  onChange={(event) => setInstruction(event.target.value)}
                  maxLength={1000}
                  placeholder="Например: предложи встречу в четверг"
                  className={FIELD}
                />
              </label>

              {draft?.conversation_state === "AWAITING" && (
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={followUp}
                    onChange={(event) => setFollowUp(event.target.checked)}
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-line accent-[var(--accent)]"
                  />
                  <span className="text-[12px] leading-relaxed text-fg">
                    Всё равно подготовить напоминание
                    <span className="block text-[11px] text-muted">
                      Клиент не ответил на прошлое сообщение — повтор без причины его оттолкнёт.
                    </span>
                  </span>
                </label>
              )}

              {draft && (
                <p className="text-[10px] text-muted">
                  Контекст: {draft.usage.messages_used} сообщений
                  {draft.usage.summary_used && " + сжатая история"}
                  {draft.usage.fragments_used > 0 &&
                    `, материалов из базы знаний: ${draft.usage.fragments_used}`}
                  {draft.usage.attachments_offered > 0 &&
                    ` (можно приложить: ${draft.usage.attachments_offered})`}
                </p>
              )}
            </>
          )}

          {error && (
            <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">
              {error}
            </p>
          )}
        </div>

        <footer className="flex flex-wrap gap-2 border-t border-line p-4">
          <button
            type="button"
            disabled={sending || !text.trim()}
            onClick={() => void send()}
            className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-50"
          >
            {sending ? <Loader2 className="animate-spin" size={15} /> : <Send size={15} />}
            Отправить
            {selected.length > 0 && ` + ${selected.length} файл`}
          </button>
          <button
            type="button"
            disabled={generating || sending}
            onClick={() => void regenerate()}
            className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-[13px] font-semibold transition-colors hover:bg-hovered disabled:opacity-50"
          >
            {generating ? (
              <Loader2 className="animate-spin" size={15} />
            ) : (
              <RefreshCw size={15} />
            )}
            Перегенерировать
          </button>
          <button
            type="button"
            onClick={onClose}
            className="ml-auto rounded-xl px-4 py-2 text-[13px] font-semibold text-muted hover:bg-hovered"
          >
            Отмена
          </button>
        </footer>
      </div>
    </div>
  );
}
