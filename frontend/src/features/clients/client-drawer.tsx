"use client";

import { AlertTriangle, Bot, BotOff, CalendarClock, Check, Loader2, MessageSquare, Save, Sparkles, Trash2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ChannelChips } from "@/components/ui/channel-chips";
import { AiDraftDialog } from "@/features/messages/ai-draft-dialog";
import { api } from "@/lib/api";
import type { ClientWorkspace, Contact } from "@/lib/contracts";

type Tab = "data" | "chat" | "history";

const FIELD =
  "w-full rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none focus:border-line-strong";

function toLocalDateInput(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}

function formatDate(value: string | null): string {
  if (!value) return "не назначено";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "не назначено" : date.toLocaleString("ru-RU");
}

function touchLabel(touch: ClientWorkspace["touch"]): string {
  if (touch.touch_status === "DELETE_PENDING") return `Удаление без ответа: ${formatDate(touch.next_attempt_at)}`;
  if (touch.touch_status === "ARCHIVE_PENDING") return `Ждём последний ответ до ${formatDate(touch.next_attempt_at)}, затем архив`;
  if (touch.schedule_reason) return touch.schedule_reason;
  if (touch.touch_status === "CANCELLED" || touch.touch_status === "SENT") return "Дальнейшие касания не запланированы";
  if (touch.touch_status === "WAITING_REVIEW") return "Сообщение ожидает подтверждения";
  if (touch.touch_status === "PAUSED") return "AI выключен — касание на паузе";
  if (touch.touch_status === "RETRY") return `Повторная попытка: ${formatDate(touch.next_attempt_at)}`;
  if (touch.first_touch_pending) return `В очереди: ${formatDate(touch.next_attempt_at)}`;
  return `${touch.waiting_for_reply ? "Ждём ответа до" : "Запланировано"}: ${formatDate(touch.next_attempt_at || touch.scheduled_for)}`;
}

function Field({
  label,
  name,
  defaultValue,
  type = "text",
  ...rest
}: {
  label: string;
  name: string;
  defaultValue?: string;
  type?: string;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block min-w-0">
      <span className="mb-1 block text-[11px] font-semibold text-muted">{label}</span>
      <input
        name={name}
        type={type}
        defaultValue={defaultValue}
        aria-label={label}
        className={FIELD}
        {...rest}
      />
    </label>
  );
}

export function ClientDrawer({
  leadId,
  onClose,
  onUpdated,
}: {
  leadId: string;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const router = useRouter();
  const [workspace, setWorkspace] = useState<ClientWorkspace | null>(null);
  const [tab, setTab] = useState<Tab>("data");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [touchAt, setTouchAt] = useState("");

  useEffect(() => {
    let active = true;
    api<ClientWorkspace>(`/leads/${leadId}/workspace`)
      .then((result) => {
        if (active) {
          setWorkspace(result);
          setTouchAt(toLocalDateInput(result.touch?.next_attempt_at ?? result.touch?.scheduled_for));
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Карточку загрузить не удалось.");
        }
      });
    return () => {
      active = false;
    };
  }, [leadId]);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspace || busy) return;
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "").trim();
    const title = read("title");
    if (!title) return;

    setBusy(true);
    setError("");
    try {
      const details = {
        first_name: read("first_name") || title,
        phone: read("phone") || null,
        email: read("email") || null,
        whatsapp: read("whatsapp") || null,
        telegram: read("telegram") || null,
        instagram: read("instagram") || null,
      };
      // A card created by name alone has no contact yet; entering any detail here is
      // what makes that client reachable, so the contact is created on the spot.
      let contactId = workspace.contact?.id ?? null;
      if (workspace.contact) {
        await api(`/contacts/${workspace.contact.id}`, {
          method: "PATCH",
          body: JSON.stringify({ values: details, reason: "Updated from client card" }),
        });
      } else if (details.phone || details.whatsapp || details.telegram || details.instagram) {
        contactId = (
          await api<Contact>("/contacts", { method: "POST", body: JSON.stringify(details) })
        ).id;
      }

      await api(`/leads/${leadId}`, {
        method: "PATCH",
        body: JSON.stringify({
          title,
          source: read("source") || null,
          notes: read("notes") || null,
          ...(contactId && contactId !== workspace.contact?.id ? { contact_id: contactId } : {}),
          expected_version: workspace.lead.version,
        }),
      });

      onUpdated();
      setWorkspace(await api<ClientWorkspace>(`/leads/${leadId}/workspace`));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сохранить карточку не удалось.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleAI() {
    if (!workspace || busy) return;
    const paused = !workspace.lead.ai_paused;
    setBusy(true);
    setError("");
    try {
      await api(`/leads/${leadId}/ai-control`, {
        method: "POST",
        body: JSON.stringify({
          paused,
          expected_version: workspace.lead.version,
          reason: paused ? "Paused by operator in client card" : "Resumed by operator",
        }),
      });
      setWorkspace(await api<ClientWorkspace>(`/leads/${leadId}/workspace`));
      onUpdated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Изменить режим AI не удалось.");
    } finally {
      setBusy(false);
    }
  }

  async function saveTouchSchedule() {
    if (!workspace || !touchAt || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`/leads/${leadId}/touch-plan`, {
        method: "PUT",
        body: JSON.stringify({ scheduled_for: new Date(touchAt).toISOString() }),
      });
      const next = await api<ClientWorkspace>(`/leads/${leadId}/workspace`);
      setWorkspace(next);
      setTouchAt(toLocalDateInput(next.touch?.next_attempt_at ?? next.touch?.scheduled_for));
      onUpdated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось назначить касание.");
    } finally {
      setBusy(false);
    }
  }

  async function clearAttention() {
    if (!workspace || busy) return;
    setBusy(true);
    try {
      await api(`/leads/${leadId}/attention`, { method: "POST", body: JSON.stringify({ clear: true }) });
      setWorkspace(await api<ClientWorkspace>(`/leads/${leadId}/workspace`));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось снять отметку.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteLead() {
    if (!workspace || busy) return;
    if (!window.confirm(`Удалить карточку «${workspace.lead.title}»? Это действие необратимо.`)) return;
    setBusy(true);
    setError("");
    try {
      await api(`/leads/${leadId}`, { method: "DELETE" });
      onUpdated();
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось удалить карточку.");
    } finally {
      setBusy(false);
    }
  }

  const contact = workspace?.contact ?? null;
  const tabs: ReadonlyArray<readonly [Tab, string, number | null]> = [
    ["data", "Данные", null],
    ["chat", "Переписка", workspace?.messages.length ?? 0],
    ["history", "История", workspace?.audit.length ?? 0],
  ];

  return (
    <div className="fixed inset-0 z-[70] bg-black/45" role="presentation" onClick={onClose}>
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Карточка клиента"
        onClick={(event) => event.stopPropagation()}
        className="ml-auto flex h-full w-full max-w-lg flex-col overflow-hidden border-l border-line bg-panel shadow-raised"
      >
        <header className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-[17px] font-bold text-heading">
              {workspace?.lead.title ?? "Загружаем карточку…"}
            </h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              {workspace && (
                <span
                  className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                    workspace.lead.ai_paused
                      ? "border-warn-border bg-warn-soft text-warn"
                      : "border-accent-border bg-accent-soft text-accent"
                  }`}
                >
                  {workspace.lead.ai_paused ? "AI на паузе" : "AI активен"}
                </span>
              )}
              <ChannelChips contact={contact} />
            </div>
          </div>
          <button
            type="button"
            aria-label="Закрыть"
            onClick={onClose}
            className="shrink-0 rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
          >
            <X size={18} />
          </button>
        </header>

        <nav className="flex gap-1 border-b border-line px-3 py-2">
          {tabs.map(([value, label, count]) => (
            <button
              key={value}
              type="button"
              onClick={() => setTab(value)}
              aria-current={tab === value ? "page" : undefined}
              className={`flex items-center gap-1.5 rounded-[10px] px-3 py-1.5 text-[12px] font-semibold transition-colors ${
                tab === value ? "bg-selected text-heading" : "text-muted hover:bg-hovered"
              }`}
            >
              {label}
              {count !== null && count > 0 && (
                <span className="rounded-full bg-subtle px-1.5 text-[10px]">{count}</span>
              )}
            </button>
          ))}
        </nav>

        {!workspace && !error ? (
          <div className="grid flex-1 place-items-center text-sm text-muted">
            <span className="flex items-center gap-2">
              <Loader2 className="animate-spin" size={18} />
              Загружаем…
            </span>
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto p-5">
            {error && (
              <p className="mb-4 rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
                {error}
              </p>
            )}

            {workspace && tab === "data" && (
              <form onSubmit={save} className="space-y-3">
                <section className="rounded-xl border border-line bg-subtle p-3">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-[12px] font-bold text-heading">
                        {workspace.touch.touch_status === "DELETE_PENDING" ? "Запланировано удаление" : workspace.touch.touch_status === "ARCHIVED" ? "Архив: нет ответа" : workspace.touch.waiting_for_reply ? "Ожидание ответа клиента" : workspace.touch.first_touch_pending ? "Первое касание" : "План общения"}
                      </p>
                      {workspace.touch.waiting_for_reply && ["PLANNED", "RETRY"].includes(workspace.touch.touch_status) && <p className="mt-2 text-[11px] text-muted">
                        Если клиент не ответит — напоминание №{(workspace.touch.reminders_sent ?? 0) + 1}.
                        {workspace.touch.next_after_send_days != null ? ` После успешной отправки следующее ожидание — ${workspace.touch.next_after_send_days} дн.` : " Затем завершение цепочки по её настройкам."}
                      </p>}
                      {workspace.touch.followup_plan?.transition_error && <p className="mt-2 text-[11px] text-warn">{workspace.touch.followup_plan.transition_error}</p>}
                      <p className="mt-1 text-[11px] text-muted">
                        {touchLabel(workspace.touch)}
                      </p>
                      {workspace.touch.followup_plan?.mode === "progressive" && <p className="mt-2 text-[11px] text-muted">
                        Прогрессивная цепочка: {workspace.touch.followup_plan.intervals_days?.join(" → ")} дн.
                        Отправлено {workspace.touch.followup_plan.completed ?? 0} из {workspace.touch.followup_plan.intervals_days?.length ?? 0}.
                        {workspace.touch.followup_plan.delete_after && " После последнего касания и ожидания ответа лид будет удалён."}
                        {!workspace.touch.followup_plan.delete_after && " После последнего касания и ожидания ответа — архив с сохранением истории."}
                      </p>}
                      {workspace.touch.last_touch_error && <p className="mt-2 text-[11px] text-warn">{workspace.touch.last_touch_error}</p>}
                    </div>
                    <CalendarClock size={17} className="shrink-0 text-muted" />
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <input
                      aria-label="Дата следующего касания"
                      type="datetime-local"
                      value={touchAt}
                      onChange={(event) => setTouchAt(event.target.value)}
                      className="rounded-lg border border-line bg-panel px-2 py-1.5 text-[12px] text-fg"
                    />
                    <button
                      type="button"
                      disabled={busy || !touchAt}
                      onClick={() => void saveTouchSchedule()}
                      className="rounded-lg border border-line px-3 py-1.5 text-[12px] font-semibold hover:bg-hovered disabled:opacity-60"
                    >
                      {workspace.touch.touch_status === "DELETE_PENDING" ? "Отменить удаление и назначить касание" : workspace.touch.touch_status === "ARCHIVED" ? "Вернуть в работу и назначить касание" : "Назначить"}
                    </button>
                  </div>
                  {workspace.touch.overdue_days > 0 && (
                    <p className="mt-2 text-[11px] text-warn">
                      Просрочено на {workspace.touch.overdue_days} дн. Следующая попытка: {formatDate(workspace.touch.next_attempt_at)}.
                    </p>
                  )}
                </section>
                {workspace.touch.attention_required && (
                  <section className="flex items-start justify-between gap-3 rounded-xl border border-warn-border bg-warn-soft p-3">
                    <div className="flex gap-2 text-[12px] text-warn">
                      <AlertTriangle size={16} className="mt-0.5 shrink-0" />
                      <span><b className="block">Требуется менеджер</b>{workspace.touch.attention_reason || "Нужна проверка лида"}</span>
                    </div>
                    <button type="button" disabled={busy} onClick={() => void clearAttention()} className="shrink-0 rounded-lg border border-warn-border px-2 py-1 text-[11px] font-semibold">
                      <Check size={13} className="mr-1 inline" />Решено
                    </button>
                  </section>
                )}
                <Field label="Название" name="title" defaultValue={workspace.lead.title} required />
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field
                    label="Контактное лицо"
                    name="first_name"
                    defaultValue={contact?.first_name ?? ""}
                  />
                  <Field label="Телефон" name="phone" defaultValue={contact?.phone ?? ""} />
                  <Field label="WhatsApp" name="whatsapp" defaultValue={contact?.whatsapp ?? ""} />
                  <Field label="Telegram" name="telegram" defaultValue={contact?.telegram ?? ""} />
                  <Field
                    label="Instagram"
                    name="instagram"
                    defaultValue={contact?.instagram ?? ""}
                  />
                  <Field
                    label="Email"
                    name="email"
                    type="email"
                    defaultValue={contact?.email ?? ""}
                  />
                  <Field label="Источник" name="source" defaultValue={workspace.lead.source ?? ""} />
                </div>
                <label className="block min-w-0">
                  <span className="mb-1 block text-[11px] font-semibold text-muted">
                    Примечание
                  </span>
                  <textarea
                    name="notes"
                    defaultValue={workspace.lead.notes ?? ""}
                    maxLength={4000}
                    rows={4}
                    className={`${FIELD} resize-y`}
                  />
                </label>

                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    disabled={busy}
                    className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60"
                  >
                    {busy ? <Loader2 className="animate-spin" size={15} /> : <Save size={15} />}
                    Сохранить
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void toggleAI()}
                    className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-[13px] font-semibold transition-colors hover:bg-hovered disabled:opacity-60"
                  >
                    {workspace.lead.ai_paused ? <Bot size={15} /> : <BotOff size={15} />}
                    {workspace.lead.ai_paused ? "Включить AI" : "Остановить AI"}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void deleteLead()}
                    className="inline-flex items-center gap-2 rounded-xl border border-danger-border px-4 py-2 text-[13px] font-semibold text-danger transition-colors hover:bg-danger-soft disabled:opacity-60"
                  >
                    <Trash2 size={15} />
                    Удалить
                  </button>
                </div>
                <p className="text-[11px] leading-relaxed text-muted">
                  {workspace.lead.ai_paused
                    ? "Автоматические ответы этому клиенту остановлены. Ручные сообщения по-прежнему доступны."
                    : "AI отвечает только через активные правила этапа."}
                </p>
              </form>
            )}

            {workspace && tab === "chat" && (
              <div className="space-y-3">
                <div className="space-y-2">
                  {workspace.messages.slice(-30).map((message) => (
                    <div
                      key={message.id}
                      className={`max-w-[85%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-[12px] ${
                        message.direction === "OUT"
                          ? "ml-auto bg-solid text-solid-fg"
                          : "border border-line bg-subtle text-fg"
                      }`}
                    >
                      {message.body}
                    </div>
                  ))}
                  {workspace.messages.length === 0 && (
                    <p className="py-8 text-center text-[12px] text-muted">Переписки пока нет.</p>
                  )}
                </div>
                {contact && (
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setDrafting(true)}
                      className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover"
                    >
                      <Sparkles size={15} />
                      Подготовить сообщение ИИ
                    </button>
                    <button
                      type="button"
                      onClick={() => router.push(`/messages?contact=${contact.id}`)}
                      className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-[13px] font-semibold transition-colors hover:bg-hovered"
                    >
                      <MessageSquare size={15} />
                      Открыть в «Сообщениях»
                    </button>
                  </div>
                )}
              </div>
            )}

            {workspace && tab === "history" && (
              <div className="space-y-2">
                {workspace.audit.map((entry) => (
                  <div key={entry.id} className="rounded-xl border border-line p-3 text-[12px]">
                    <b className="text-heading">{entry.action}</b>
                    <p className="mt-1 text-muted">
                      {entry.reason || "Без комментария"} ·{" "}
                      {new Date(entry.timestamp).toLocaleString("ru-RU")}
                    </p>
                  </div>
                ))}
                {workspace.audit.length === 0 && (
                  <p className="py-8 text-center text-[12px] text-muted">Изменений пока нет.</p>
                )}
              </div>
            )}
          </div>
        )}

        {drafting && contact && (
          <AiDraftDialog
            contactId={contact.id}
            contactName={contact.first_name}
            leadId={leadId}
            onClose={() => setDrafting(false)}
            onSent={async () => {
              setWorkspace(await api<ClientWorkspace>(`/leads/${leadId}/workspace`));
              onUpdated();
            }}
          />
        )}
      </aside>
    </div>
  );
}
