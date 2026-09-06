"use client";

import { Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Stage } from "@/lib/contracts";

/**
 * Creates the lead that appears on the board, plus a contact when a phone number is
 * given — the phone is what makes the client reachable from the messenger, so the two
 * are captured together rather than in separate flows.
 */
export function AddClientDialog({
  pipelineId,
  stages,
  onClose,
  onCreated,
}: {
  pipelineId: string;
  stages: Stage[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stageId, setStageId] = useState(stages[0]?.id ?? "");
  const [firstTouchMode, setFirstTouchMode] = useState<"queue" | "now">("queue");
  const [queueTime, setQueueTime] = useState<string | null>(null);

  useEffect(() => {
    if (!stageId) return;
    let current = true;
    void api<{ scheduled_for: string }>(`/leads/first-touch-preview?stage_id=${encodeURIComponent(stageId)}`)
      .then((result) => {
        if (current) setQueueTime(result.scheduled_for);
      })
      .catch(() => {
        if (current) setQueueTime(null);
      });
    return () => { current = false; };
  }, [stageId]);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const title = String(form.get("title") ?? "").trim();
    const phone = String(form.get("phone") ?? "").trim();
    const email = String(form.get("email") ?? "").trim();
    const source = String(form.get("source") ?? "").trim();
    const notes = String(form.get("notes") ?? "").trim();
    if (!title || !stageId) return;

    setBusy(true);
    setError("");
    try {
      await api("/leads/client", {
        method: "POST",
        body: JSON.stringify({
          contact: {
            first_name: title,
            phone: phone || null,
            email: email || null,
            // The number given here is the one the operator intends to write to, so it
            // doubles as the WhatsApp handle until the card says otherwise.
            whatsapp: phone || null,
          },
          lead: {
            title,
            pipeline_id: pipelineId,
            stage_id: stageId,
            ...(source ? { source } : {}),
            ...(notes ? { notes } : {}),
          },
          first_touch_mode: firstTouchMode,
        }),
      });
      onCreated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Клиента не удалось создать.");
    } finally {
      setBusy(false);
    }
  }

  const field =
    "w-full rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none placeholder:text-muted focus:border-line-strong";

  return (
    <div
      className="fixed inset-0 z-[70] grid place-items-center bg-black/55 p-4 backdrop-blur-sm"
      role="presentation"
      onClick={onClose}
    >
      <form
        onSubmit={submit}
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="add-client-title"
        className="w-full max-w-md overflow-hidden rounded-2xl border border-line bg-panel shadow-raised"
      >
        <div className="flex items-start justify-between gap-3 border-b border-line p-5">
          <div>
            <h2 id="add-client-title" className="text-[17px] font-bold text-heading">
              Новый клиент
            </h2>
            <p className="mt-1 text-[12px] text-muted">
              Выберите начальный этап — позже карточку можно перемещать по Kanban.
            </p>
          </div>
          <button
            type="button"
            aria-label="Закрыть"
            onClick={onClose}
            className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
          >
            <X size={18} />
          </button>
        </div>

        <div className="space-y-3 p-5">
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">
              Имя или компания
            </span>
            <input name="title" required maxLength={200} autoFocus className={field} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">
              Начальный этап
            </span>
            <select name="stage_id" required value={stageId} onChange={(event) => setStageId(event.target.value)} className={field}>
              {stages.map((stage) => (
                <option key={stage.id} value={stage.id}>
                  {stage.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">Телефон</span>
            <input name="phone" type="tel" placeholder="+7 701 000 00 00" className={field} />
            <span className="mt-1 block text-[11px] text-muted">
              Нужен, чтобы писать клиенту из раздела «Сообщения».
            </span>
          </label>
          <fieldset className="space-y-2 rounded-xl border border-line bg-subtle p-3">
            <legend className="px-1 text-[12px] font-semibold text-muted">Первое касание</legend>
            <label className="flex cursor-pointer items-start gap-2 rounded-lg p-1 text-[13px] text-fg">
              <input
                type="radio"
                name="first_touch_mode"
                value="queue"
                checked={firstTouchMode === "queue"}
                onChange={() => setFirstTouchMode("queue")}
              />
              <span>
                <b className="font-semibold">Поставить в очередь</b>
                <span className="mt-0.5 block text-[11px] text-muted">
                  {queueTime
                    ? `Первое касание: ${new Date(queueTime).toLocaleString("ru-RU")}`
                    : "Рассчитываем время первого касания…"}
                </span>
              </span>
            </label>
            <label className="flex cursor-pointer items-start gap-2 rounded-lg p-1 text-[13px] text-fg">
              <input
                type="radio"
                name="first_touch_mode"
                value="now"
                checked={firstTouchMode === "now"}
                onChange={() => setFirstTouchMode("now")}
              />
              <span>
                <b className="font-semibold">Написать сейчас</b>
                <span className="mt-0.5 block text-[11px] text-muted">
                  Клиент займёт первый слот, а автоматическая очередь сдвинется дальше.
                </span>
              </span>
            </label>
          </fieldset>
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">Email</span>
            <input name="email" type="email" className={field} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">Источник</span>
            <input name="source" placeholder="instagram" maxLength={120} className={field} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">Примечание</span>
            <textarea
              name="notes"
              maxLength={4000}
              rows={3}
              placeholder="Что важно помнить о клиенте"
              className={`${field} resize-y`}
            />
          </label>
          {error && (
            <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
              {error}
            </p>
          )}
        </div>

        <div className="flex justify-end gap-2 border-t border-line p-5">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-line px-4 py-2.5 text-[13px] font-semibold text-fg transition-colors hover:bg-hovered"
          >
            Отмена
          </button>
          <button
            type="submit"
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60"
          >
            {busy && <Loader2 className="animate-spin" size={16} />}
            Создать
          </button>
        </div>
      </form>
    </div>
  );
}
