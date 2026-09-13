"use client";

import { AlertTriangle, ArrowRight, Check, Loader2, MessageSquareText, X } from "lucide-react";
import { useState } from "react";
import { createPortal } from "react-dom";
import { api } from "@/lib/api";
import type { PendingAction } from "@/lib/contracts";

// Not a registered AI tool (see backend/app/modules/csv_import), so it cannot be
// confirmed through the generic /pending-actions executor -- it has its own apply
// endpoint, the same way AI onboarding does.
const CSV_IMPORT_TOOL_KEY = "apply_contacts_import";

type PreviewRecord = Record<string, unknown>;

function record(value: unknown): PreviewRecord {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as PreviewRecord)
    : {};
}

function text(value: unknown, fallback = "Не указано") {
  return typeof value === "string" && value.trim() ? value : fallback;
}

const fieldLabels: Record<string, string> = {
  action: "Действие",
  body: "Сообщение",
  channel: "Канал",
  count: "Количество",
  current_next_attempt_at: "Текущее касание",
  changes: "Изменения",
  entity: "Карточка",
  from: "Откуда",
  operation: "Операция",
  remaining_queue_to_repace: "Остальных лидов в очереди",
  reason: "Причина",
  target: "Объект",
  to: "Куда",
};

const operationLabels: Record<string, string> = {
  bulk: "Массовое изменение",
  bulk_delete: "Массовое удаление",
  create: "Создание",
  execute: "Выполнение действия",
  move: "Перемещение карточки",
  prioritize_touch: "Поставить первым в очередь касаний",
  send: "Отправка сообщения",
  swap_touch_slots: "Перестановка касаний",
  update: "Изменение данных",
};

function readableLabel(key: string) {
  return fieldLabels[key] ?? key.replaceAll("_", " ");
}

function readableValue(key: string, value: unknown) {
  if (key === "operation" && typeof value === "string") {
    return operationLabels[value] ?? value.replaceAll("_", " ");
  }
  return String(value);
}

function formattedDateTime(value: unknown) {
  if (typeof value !== "string" || !value) return "Не назначено";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function GenericPreview({ preview }: { preview: PreviewRecord }) {
  return (
    <dl className="mt-4 divide-y divide-line rounded-xl border border-line bg-subtle px-4">
      {Object.entries(preview).map(([key, value]) => {
        if (value === null || value === undefined || value === "") return null;
        const displayed =
          typeof value === "object"
            ? Object.entries(record(value))
                .filter(([nestedKey]) => !nestedKey.endsWith("_id") && nestedKey !== "type")
                .map(([, nestedValue]) => String(nestedValue))
                .join(" · ")
            : readableValue(key, value);
        if (!displayed || key.endsWith("_id")) return null;
        return (
          <div key={key} className="grid gap-1 py-3 sm:grid-cols-[120px_1fr]">
            <dt className="text-[12px] font-semibold text-muted">{readableLabel(key)}</dt>
            <dd className="break-words text-[13px] text-fg">{displayed}</dd>
          </div>
        );
      })}
    </dl>
  );
}

function PreviewDetails({ action }: { action: PendingAction }) {
  const preview = record(action.preview);
  const entity = record(preview.entity);
  const from = record(preview.from);
  const to = record(preview.to);

  if (action.toolKey === "swap_lead_touch_slots") {
    const changes = Array.isArray(preview.changes)
      ? (preview.changes as unknown[]).map(record)
      : [];
    return (
      <div className="mt-4 space-y-3">
        <p className="text-[11px] font-bold uppercase tracking-wide text-muted">
          Перестановка касаний
        </p>
        {changes.map((change, index) => (
          <div key={`${text(change.lead)}-${index}`} className="rounded-xl border border-line bg-subtle p-4">
            <p className="break-words text-[14px] font-bold text-heading">{text(change.lead)}</p>
            <div className="mt-3 grid items-center gap-2 sm:grid-cols-[1fr_auto_1fr]">
              <div className="rounded-lg border border-line bg-panel p-3">
                <p className="text-[11px] text-muted">Было</p>
                <p className="mt-1 text-[13px] font-semibold text-fg">
                  {formattedDateTime(change.from)}
                </p>
              </div>
              <ArrowRight className="mx-auto rotate-90 text-muted sm:rotate-0" size={18} />
              <div className="rounded-lg border border-accent-border bg-accent-soft p-3">
                <p className="text-[11px] text-muted">Станет</p>
                <p className="mt-1 text-[13px] font-semibold text-heading">
                  {formattedDateTime(change.to)}
                </p>
              </div>
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (action.toolKey === "prioritize_lead_touch") {
    const lead = record(preview.lead);
    return (
      <div className="mt-4 rounded-xl border border-line bg-subtle p-4">
        <p className="text-[11px] font-bold uppercase tracking-wide text-muted">
          Первое касание в очереди
        </p>
        <p className="mt-1 break-words text-[16px] font-bold text-heading">
          {text(lead.title, "Лид без названия")}
        </p>
        <p className="mt-3 text-[13px] text-fg">
          Текущее время: {formattedDateTime(preview.current_next_attempt_at)}
        </p>
        <p className="mt-1 text-[12px] text-muted">
          Остальная очередь будет рассчитана заново: {String(preview.remaining_queue_to_repace ?? 0)} лидов.
        </p>
      </div>
    );
  }

  if (action.toolKey === "move_lead" || action.toolKey === "move_deal") {
    return (
      <div className="mt-4 rounded-xl border border-line bg-subtle p-4">
        <p className="text-[11px] font-bold uppercase tracking-wide text-muted">
          Перемещение карточки
        </p>
        <p className="mt-1 break-words text-[16px] font-bold text-heading">
          {text(entity.title, "Карточка без названия")}
        </p>
        <div className="mt-4 grid items-center gap-3 sm:grid-cols-[1fr_auto_1fr]">
          <div className="rounded-lg border border-line bg-panel p-3">
            <p className="text-[11px] text-muted">Текущий этап</p>
            <p className="mt-1 text-[14px] font-semibold text-fg">{text(from.stage_name)}</p>
          </div>
          <ArrowRight className="mx-auto rotate-90 text-muted sm:rotate-0" size={18} />
          <div className="rounded-lg border border-accent-border bg-accent-soft p-3">
            <p className="text-[11px] text-muted">Новый этап</p>
            <p className="mt-1 text-[14px] font-semibold text-heading">{text(to.stage_name)}</p>
          </div>
        </div>
      </div>
    );
  }

  if (action.toolKey === CSV_IMPORT_TOOL_KEY) {
    const pipeline = record(preview.pipeline);
    const counts = record(preview.counts);
    const stages = Array.isArray(preview.stages) ? (preview.stages as PreviewRecord[]) : [];
    const columns = Array.isArray(preview.column_mapping)
      ? (preview.column_mapping as PreviewRecord[])
      : [];
    const sample = Array.isArray(preview.sample) ? (preview.sample as PreviewRecord[]) : [];
    return (
      <div className="mt-4 space-y-4">
        <div className="rounded-xl border border-line bg-subtle p-4">
          <p className="text-[11px] font-bold uppercase tracking-wide text-muted">
            {pipeline.mode === "new" ? "Новая воронка" : "В существующую воронку"}
          </p>
          <p className="mt-1 text-[16px] font-bold text-heading">{text(pipeline.name)}</p>
          {stages.length > 0 && (
            <ul className="mt-2 space-y-1 text-[13px] text-fg">
              {stages.map((stage, index) => (
                <li key={index}>
                  <span className="font-semibold">{text(stage.name)}</span>
                  {stage.goal ? <span className="text-muted"> — {text(stage.goal)}</span> : null}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="grid grid-cols-3 gap-2 text-center">
          <div className="rounded-lg border border-line bg-panel p-3">
            <p className="text-[18px] font-bold text-heading">{text(String(counts.to_import ?? 0))}</p>
            <p className="text-[11px] text-muted">Будет добавлено</p>
          </div>
          <div className="rounded-lg border border-line bg-panel p-3">
            <p className="text-[18px] font-bold text-heading">
              {text(String(counts.duplicates_in_crm ?? 0))}
            </p>
            <p className="text-[11px] text-muted">Уже в CRM</p>
          </div>
          <div className="rounded-lg border border-line bg-panel p-3">
            <p className="text-[18px] font-bold text-heading">{text(String(counts.invalid ?? 0))}</p>
            <p className="text-[11px] text-muted">Без данных</p>
          </div>
        </div>
        {columns.length > 0 && (
          <div className="rounded-xl border border-line bg-subtle p-4">
            <p className="text-[11px] font-bold uppercase tracking-wide text-muted">Колонки</p>
            <dl className="mt-2 space-y-1 text-[13px]">
              {columns
                .filter((column) => column.maps_to !== "skip")
                .map((column, index) => (
                  <div key={index} className="flex justify-between gap-2">
                    <dt className="text-muted">{text(column.header)}</dt>
                    <dd className="font-medium text-fg">{text(column.maps_to)}</dd>
                  </div>
                ))}
            </dl>
          </div>
        )}
        {sample.length > 0 && (
          <div className="rounded-xl border border-line bg-subtle p-4">
            <p className="text-[11px] font-bold uppercase tracking-wide text-muted">Пример</p>
            <ul className="mt-2 space-y-1 text-[13px] text-fg">
              {sample.map((row, index) => (
                <li key={index}>
                  {text(row.title)} · {text(String(row.phone ?? row.email ?? ""))} ·{" "}
                  <span className="text-muted">{text(row.stage)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  }

  if (action.toolKey === "send_message") {
    const recipient = record(preview.to);
    return (
      <div className="mt-4 rounded-xl border border-line bg-subtle p-4">
        <div className="flex items-center gap-2 text-[12px] font-semibold text-muted">
          <MessageSquareText size={16} /> Сообщение WhatsApp
        </div>
        <p className="mt-3 text-[13px] text-muted">
          Получатель: {text(recipient.name)} · {text(recipient.phone)}
        </p>
        <p className="mt-3 whitespace-pre-wrap break-words rounded-lg bg-panel p-3 text-[14px] text-fg">
          {text(preview.body)}
        </p>
      </div>
    );
  }

  return <GenericPreview preview={preview} />;
}

function riskLabel(level?: string) {
  if (level === "WRITE") return "Изменение";
  if (level === "DESTRUCTIVE") return "Необратимое действие";
  if (level === "BULK") return "Массовое действие";
  return level ?? "Изменение";
}

export function PendingActionModal({
  action,
  onClose,
  onResolved,
}: {
  action: PendingAction | null;
  onClose: () => void;
  onResolved: (decision: "confirmed" | "cancelled", result?: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!action) return null;
  const isMove = action.toolKey === "move_lead" || action.toolKey === "move_deal";

  async function decide(decision: "CONFIRM" | "CANCEL") {
    if (!action || busy) return;
    setBusy(true);
    setError("");
    try {
      const result =
        decision === "CONFIRM" && action.toolKey === CSV_IMPORT_TOOL_KEY
          ? await api<Record<string, unknown>>(`/csv-import/${action.id}/apply`, {
              method: "POST",
              body: JSON.stringify({ expected_version: action.version }),
            })
          : await api<Record<string, unknown>>(`/pending-actions/${action.id}/decision`, {
              method: "POST",
              body: JSON.stringify({ decision, expected_version: action.version }),
            });
      onResolved(decision === "CONFIRM" ? "confirmed" : "cancelled", result);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Решение не удалось применить.");
    } finally {
      setBusy(false);
    }
  }

  const modal = (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center overflow-y-auto bg-black/55 p-3 backdrop-blur-sm sm:p-5"
      role="presentation"
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="hitl-title"
        className="flex max-h-[calc(100dvh-1.5rem)] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-raised sm:max-h-[calc(100dvh-2.5rem)]"
      >
        <div className="flex items-start justify-between gap-3 border-b border-line p-5">
          <div className="flex gap-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-warn-border bg-warn-soft text-warn">
              <AlertTriangle size={20} />
            </span>
            <div>
              <p className="text-[11px] font-bold uppercase tracking-wide text-muted">
                {riskLabel(action.riskLevel)}
              </p>
              <h2 id="hitl-title" className="text-[19px] font-bold text-heading">
                Требуется подтверждение
              </h2>
            </div>
          </div>
          <button
            aria-label="Закрыть"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
          >
            <X size={18} />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-5">
          <p className="text-[13px] text-muted">
            {isMove
              ? "Проверьте этапы перед применением. После подтверждения карточка будет перемещена."
              : action.toolKey === CSV_IMPORT_TOOL_KEY
                ? "Проверьте план импорта. После подтверждения контакты и карточки будут созданы."
                : "Проверьте действие перед применением. Подтверждение применит сохранённую команду."}
          </p>
          <PreviewDetails action={action} />
          {action.warnings?.map((warning) => (
            <p
              key={warning}
              className="mt-3 rounded-xl border border-warn-border bg-warn-soft p-3 text-[13px] text-warn"
            >
              {warning}
            </p>
          ))}
          {action.expiresAt && (
            <p className="mt-3 text-[11px] text-muted">
              Действует до {new Date(action.expiresAt).toLocaleString("ru-RU")}
            </p>
          )}
          {error && (
            <p className="mt-4 rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
              {error}
            </p>
          )}
        </div>

        <div className="flex flex-col-reverse gap-2 border-t border-line p-5 sm:flex-row sm:justify-end">
          <button
            disabled={busy}
            onClick={() => decide("CANCEL")}
            className="inline-flex items-center justify-center gap-2 rounded-xl border border-line px-4 py-2.5 text-[13px] font-semibold text-fg transition-colors hover:bg-hovered"
          >
            <X size={16} />
            Отменить действие
          </button>
          <button
            disabled={busy}
            onClick={() => decide("CONFIRM")}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover"
          >
            {busy ? <Loader2 className="animate-spin" size={16} /> : <Check size={16} />}
            Подтвердить
          </button>
        </div>
      </section>
    </div>
  );
  return typeof document === "undefined" ? null : createPortal(modal, document.body);
}
