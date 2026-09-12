"use client";

import {
  AlertTriangle,
  Bot,
  BotOff,
  CalendarClock,
  Check,
  MessageSquare,
  Phone,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { shortName, useSession } from "@/components/layout/session";
import { ChannelChips } from "@/components/ui/channel-chips";
import { Avatar, Button, FIELD, Field, Pill, Skeleton } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { AiDraftDialog } from "@/features/messages/ai-draft-dialog";
import { api } from "@/lib/api";
import type { ClientWorkspace, Contact, Member, Stage } from "@/lib/contracts";
import { formatDateTime, formatRelative } from "./model";

type Tab = "data" | "chat" | "history";

type TouchEvent = {
  id: string;
  event_type: string;
  scheduled_for: string | null;
  next_attempt_at: string | null;
  reason: string | null;
  created_at: string;
};

function toLocalDateInput(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

/** One sentence describing what the autopilot will do next, and when. */
function touchLabel(touch: ClientWorkspace["touch"]): string {
  if (touch.touch_status === "DELETE_PENDING") return `Удаление без ответа: ${formatDateTime(touch.next_attempt_at)}`;
  if (touch.touch_status === "ARCHIVE_PENDING")
    return `Ждём последний ответ до ${formatDateTime(touch.next_attempt_at)}, затем архив`;
  if (touch.schedule_reason) return touch.schedule_reason;
  if (touch.touch_status === "CANCELLED" || touch.touch_status === "SENT") return "Дальнейшие касания не запланированы";
  if (touch.touch_status === "WAITING_REVIEW") return "Сообщение ожидает подтверждения";
  if (touch.touch_status === "PAUSED") return "AI выключен — касание на паузе";
  if (touch.touch_status === "RETRY") return `Повторная попытка: ${formatDateTime(touch.next_attempt_at)}`;
  if (touch.first_touch_pending) return `В очереди: ${formatDateTime(touch.next_attempt_at)}`;
  return `${touch.waiting_for_reply ? "Ждём ответа до" : "Запланировано"}: ${formatDateTime(
    touch.next_attempt_at || touch.scheduled_for,
  )}`;
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[132px_minmax(0,1fr)] items-baseline gap-3 py-[7px]">
      <dt className="text-[12.5px] text-muted">{label}</dt>
      <dd className="min-w-0 truncate text-[13px] text-fg">{children}</dd>
    </div>
  );
}

/**
 * The client card: a side panel on desktop, a bottom sheet on a phone.
 *
 * Everything it can change goes through an endpoint that already existed —
 * `PATCH /leads/{id}` with the version it loaded, `/contacts`, `/ai-control`,
 * `/touch-plan`, `/attention` — and a stage change is handed back to the screen
 * so it takes the same confirmed path as a drag on the funnel.
 */
export function ClientDetail({
  leadId,
  stages,
  onClose,
  onUpdated,
  onRequestMove,
}: {
  leadId: string;
  stages: readonly Stage[];
  onClose: () => void;
  onUpdated: () => void;
  onRequestMove: (leadId: string, stageId: string, version: number) => Promise<void>;
}) {
  const router = useRouter();
  const { members, canReadMembers } = useSession();
  const [workspace, setWorkspace] = useState<ClientWorkspace | null>(null);
  const [tab, setTab] = useState<Tab>("data");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [touchAt, setTouchAt] = useState("");
  const [stageId, setStageId] = useState("");
  const [touchEvents, setTouchEvents] = useState<TouchEvent[]>([]);

  const isStuck = Boolean(
    workspace?.touch.next_attempt_at &&
      new Date(workspace.touch.next_attempt_at).getTime() < Date.now() - 10 * 60 * 1000 &&
      ["PLANNED", "RETRY"].includes(workspace.touch.touch_status),
  );

  const refresh = async () => {
    const [next, events] = await Promise.all([
      api<ClientWorkspace>(`/leads/${leadId}/workspace`),
      api<TouchEvent[]>(`/leads/${leadId}/touch-events`),
    ]);
    setWorkspace(next);
    setTouchEvents(events);
    setTouchAt(toLocalDateInput(next.touch?.next_attempt_at ?? next.touch?.scheduled_for));
    setStageId(next.lead.stage_id);
    return next;
  };

  useEffect(() => {
    let active = true;
    Promise.all([
      api<ClientWorkspace>(`/leads/${leadId}/workspace`),
      api<TouchEvent[]>(`/leads/${leadId}/touch-events`),
    ])
      .then(([result, events]) => {
        if (!active) return;
        setWorkspace(result);
        setTouchEvents(events);
        setTouchAt(toLocalDateInput(result.touch?.next_attempt_at ?? result.touch?.scheduled_for));
        setStageId(result.lead.stage_id);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Карточку загрузить не удалось.");
      });
    return () => {
      active = false;
    };
  }, [leadId]);

  async function guard(work: () => Promise<void>, fallback: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : fallback);
    } finally {
      setBusy(false);
    }
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspace) return;
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "").trim();
    const title = read("title");
    if (!title) return;

    await guard(async () => {
      const details = {
        first_name: read("first_name") || title,
        last_name: read("last_name") || null,
        phone: read("phone") || null,
        email: read("email") || null,
        whatsapp: read("whatsapp") || null,
        telegram: read("telegram") || null,
        instagram: read("instagram") || null,
      };
      // A card created by name alone has no contact yet; entering any detail here
      // is what makes that client reachable, so the contact is created on the spot.
      let contactId = workspace.contact?.id ?? null;
      if (workspace.contact) {
        await api(`/contacts/${workspace.contact.id}`, {
          method: "PATCH",
          body: JSON.stringify({ values: details, reason: "Updated from client card" }),
        });
      } else if (details.phone || details.whatsapp || details.telegram || details.instagram || details.email) {
        contactId = (await api<Contact>("/contacts", { method: "POST", body: JSON.stringify(details) })).id;
      }

      const owner = read("responsible_membership_id");
      await api(`/leads/${leadId}`, {
        method: "PATCH",
        body: JSON.stringify({
          title,
          source: read("source") || null,
          notes: read("notes") || null,
          ...(canReadMembers ? { responsible_membership_id: owner || null } : {}),
          ...(contactId && contactId !== workspace.contact?.id ? { contact_id: contactId } : {}),
          expected_version: workspace.lead.version,
        }),
      });

      onUpdated();
      await refresh();
    }, "Сохранить карточку не удалось.");
  }

  const contact = workspace?.contact ?? null;
  const owner: Member | undefined = workspace?.lead.responsible_membership_id
    ? members.find((member) => member.membership_id === workspace.lead.responsible_membership_id)
    : undefined;
  const name = contact
    ? [contact.first_name, contact.last_name].filter(Boolean).join(" ")
    : (workspace?.lead.title ?? "");
  const stage = stages.find((item) => item.id === workspace?.lead.stage_id);
  const timeline = [
    ...(workspace?.activities ?? []).map((item) => ({
      id: `a-${item.id}`,
      at: item.occurred_at,
      title: item.type,
      body: "",
    })),
    ...(workspace?.audit ?? []).map((item) => ({
      id: `x-${item.id}`,
      at: item.timestamp,
      title: item.action,
      body: item.reason ?? "",
    })),
    ...touchEvents.map((item) => ({
      id: `t-${item.id}`,
      at: item.created_at,
      title: `Касание: ${item.event_type}`,
      body: item.reason ?? "Без причины",
    })),
  ].sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());

  const tabs: ReadonlyArray<readonly [Tab, string, number]> = [
    ["data", "Данные", 0],
    ["chat", "Переписка", workspace?.messages.length ?? 0],
    ["history", "История", timeline.length],
  ];

  return (
    <Sheet
      variant="panel"
      title={name || "Загружаем карточку…"}
      subtitle={workspace ? `${stage?.name ?? "Без этапа"} · создан ${formatDateTime(workspace.lead.created_at)}` : undefined}
      onClose={onClose}
      headerAside={
        workspace ? (
          <Pill tone={workspace.lead.ai_paused ? "warn" : "success"} className="mt-0.5">
            {workspace.lead.ai_paused ? "AI на паузе" : "AI активен"}
          </Pill>
        ) : undefined
      }
      bodyClassName="pt-4"
    >
      <div className="px-5">
        {error && (
          <p role="alert" className="mb-3 rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
            {error}
          </p>
        )}

        {!workspace ? (
          <div className="space-y-3 py-2">
            <Skeleton className="h-14 w-full rounded-[12px]" />
            <Skeleton className="h-9 w-2/3" />
            <Skeleton className="h-9 w-1/2" />
            <Skeleton className="h-28 w-full rounded-[12px]" />
          </div>
        ) : (
          <>
            {/* Identity + the two things you do most often, above the fold. */}
            <div className="flex items-center gap-3 pb-3">
              <Avatar name={name} size={48} />
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <ChannelChips contact={contact} />
                {!contact && <span className="text-[12px] text-faint">Контакт не заведён</span>}
              </div>
            </div>
            <div className="flex flex-wrap gap-2 pb-3">
              <Button
                size="sm"
                disabled={!contact?.phone}
                onClick={() => {
                  window.location.href = `tel:${(contact?.phone ?? "").replace(/[^\d+]/g, "")}`;
                }}
              >
                <Phone size={14} strokeWidth={1.9} />
                Позвонить
              </Button>
              <Button size="sm" disabled={!contact} onClick={() => router.push(`/messages?contact=${contact?.id}`)}>
                <MessageSquare size={14} strokeWidth={1.9} />
                Написать
              </Button>
              <Button size="sm" disabled={!contact} onClick={() => setDrafting(true)}>
                <Sparkles size={14} strokeWidth={1.9} />
                Черновик ИИ
              </Button>
              <Button
                size="sm"
                busy={busy}
                onClick={() =>
                  void guard(async () => {
                    const paused = !workspace.lead.ai_paused;
                    await api(`/leads/${leadId}/ai-control`, {
                      method: "POST",
                      body: JSON.stringify({
                        paused,
                        expected_version: workspace.lead.version,
                        reason: paused ? "Paused by operator in client card" : "Resumed by operator",
                      }),
                    });
                    await refresh();
                    onUpdated();
                  }, "Изменить режим AI не удалось.")
                }
              >
                {workspace.lead.ai_paused ? <Bot size={14} strokeWidth={1.9} /> : <BotOff size={14} strokeWidth={1.9} />}
                {workspace.lead.ai_paused ? "Включить AI" : "Остановить AI"}
              </Button>
            </div>
          </>
        )}
      </div>

      <nav className="sticky top-0 z-10 flex gap-1 border-y border-line bg-panel px-4 py-1.5">
        {tabs.map(([value, label, count]) => (
          <button
            key={value}
            type="button"
            onClick={() => setTab(value)}
            aria-current={tab === value ? "page" : undefined}
            className={`flex h-8 items-center gap-1.5 rounded-[8px] px-3 text-[12.5px] font-medium transition-colors
                        ${tab === value ? "bg-selected text-heading" : "text-muted hover:bg-selected hover:text-fg"}`}
          >
            {label}
            {count > 0 && (
              <span className="rounded-full bg-panel-subtle px-1.5 text-[10.5px] leading-[16px] text-faint">{count}</span>
            )}
          </button>
        ))}
      </nav>

      {workspace && (
        <div className="px-5 py-4">
          {tab === "data" && (
            <form onSubmit={save} className="space-y-4">
              {/* --- Autopilot plan --- */}
              <section className="rounded-[12px] border border-line bg-panel-subtle p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-[12.5px] font-semibold text-heading">
                      {workspace.touch.touch_status === "DELETE_PENDING"
                        ? "Запланировано удаление"
                        : workspace.touch.touch_status === "ARCHIVED"
                          ? "Архив: нет ответа"
                          : workspace.touch.waiting_for_reply
                            ? "Ожидание ответа клиента"
                            : workspace.touch.first_touch_pending
                              ? "Первое касание"
                              : "План общения"}
                    </p>
                    <p className="mt-1 text-[12px] leading-snug text-muted">{touchLabel(workspace.touch)}</p>
                    {workspace.touch.followup_plan?.mode === "progressive" && (
                      <p className="mt-1.5 text-[11.5px] leading-snug text-muted">
                        Прогрессивная цепочка: {workspace.touch.followup_plan.intervals_days?.join(" → ")} дн. Отправлено{" "}
                        {workspace.touch.followup_plan.completed ?? 0} из{" "}
                        {workspace.touch.followup_plan.intervals_days?.length ?? 0}.
                      </p>
                    )}
                    {workspace.touch.followup_plan?.transition_error && (
                      <p className="mt-1.5 text-[11.5px] text-warn">{workspace.touch.followup_plan.transition_error}</p>
                    )}
                    {workspace.touch.last_touch_error && (
                      <p className="mt-1.5 text-[11.5px] text-warn">{workspace.touch.last_touch_error}</p>
                    )}
                    {workspace.touch.overdue_days > 0 && (
                      <p className="mt-1.5 text-[11.5px] text-warn">
                        Просрочено на {workspace.touch.overdue_days} дн.
                      </p>
                    )}
                  </div>
                  <CalendarClock size={16} className="mt-0.5 shrink-0 text-muted" strokeWidth={1.8} />
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <input
                    aria-label="Дата следующего касания"
                    type="datetime-local"
                    value={touchAt}
                    onChange={(event) => setTouchAt(event.target.value)}
                    className="h-[30px] rounded-[8px] border border-line bg-panel px-2 text-[12px] text-fg outline-none"
                  />
                  <Button
                    size="sm"
                    disabled={!touchAt}
                    busy={busy}
                    onClick={() =>
                      void guard(async () => {
                        await api(`/leads/${leadId}/touch-plan`, {
                          method: "PUT",
                          body: JSON.stringify({ scheduled_for: new Date(touchAt).toISOString() }),
                        });
                        await refresh();
                        onUpdated();
                      }, "Не удалось назначить касание.")
                    }
                  >
                    {workspace.touch.touch_status === "ARCHIVED" ? "Вернуть в работу" : "Назначить"}
                  </Button>
                </div>
                {isStuck && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      busy={busy}
                      onClick={() =>
                        void guard(async () => {
                          await api(`/leads/${leadId}/touch-now`, { method: "POST" });
                          await refresh();
                          onUpdated();
                        }, "Не удалось поставить касание первым в очереди.")
                      }
                    >
                      Касание сейчас
                    </Button>
                    <Button
                      size="sm"
                      busy={busy}
                      onClick={() =>
                        void guard(async () => {
                          await api(`/leads/${leadId}/touch-queue`, { method: "POST" });
                          await refresh();
                          onUpdated();
                        }, "Не удалось вернуть лид в очередь.")
                      }
                    >
                      В очередь
                    </Button>
                  </div>
                )}
              </section>

              {workspace.touch.attention_required && (
                <section className="flex items-start justify-between gap-3 rounded-[12px] border border-warn-border bg-warn-soft p-3">
                  <span className="flex min-w-0 gap-2 text-[12.5px] text-warn">
                    <AlertTriangle size={15} className="mt-0.5 shrink-0" strokeWidth={1.9} />
                    <span className="min-w-0">
                      <b className="block font-semibold">Требуется менеджер</b>
                      {workspace.touch.attention_reason || "Нужна проверка карточки"}
                    </span>
                  </span>
                  <Button
                    size="sm"
                    busy={busy}
                    onClick={() =>
                      void guard(async () => {
                        await api(`/leads/${leadId}/attention`, {
                          method: "POST",
                          body: JSON.stringify({ clear: true }),
                        });
                        await refresh();
                      }, "Не удалось снять отметку.")
                    }
                  >
                    <Check size={14} strokeWidth={2} />
                    Решено
                  </Button>
                </section>
              )}

              {/* --- Stage --- */}
              <section>
                <h3 className="mb-2 text-[11.5px] font-medium uppercase tracking-[.04em] text-faint">Этап воронки</h3>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Этап воронки"
                    value={stageId}
                    onChange={(event) => setStageId(event.target.value)}
                    className={`${FIELD} h-[34px] w-auto min-w-[180px] flex-1 py-0`}
                  >
                    {stages.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </select>
                  <Button
                    size="sm"
                    disabled={stageId === workspace.lead.stage_id}
                    busy={busy}
                    onClick={() =>
                      void guard(async () => {
                        await onRequestMove(leadId, stageId, workspace.lead.version);
                        await refresh();
                      }, "Перемещение не удалось.")
                    }
                  >
                    Переместить
                  </Button>
                </div>
                <p className="mt-1.5 text-[11.5px] leading-snug text-faint">
                  Этап меняется только после ответа backend или подтверждения оператором.
                </p>
              </section>

              {/* --- Contact + CRM fields --- */}
              <section className="space-y-3.5">
                <h3 className="text-[11.5px] font-medium uppercase tracking-[.04em] text-faint">Контакты</h3>
                <div className="grid gap-3.5 sm:grid-cols-2">
                  <Field label="Имя">
                    <input name="first_name" defaultValue={contact?.first_name ?? ""} maxLength={120} className={FIELD} />
                  </Field>
                  <Field label="Фамилия">
                    <input name="last_name" defaultValue={contact?.last_name ?? ""} maxLength={120} className={FIELD} />
                  </Field>
                  <Field label="Телефон">
                    <input name="phone" defaultValue={contact?.phone ?? ""} maxLength={50} className={FIELD} />
                  </Field>
                  <Field label="Email">
                    <input name="email" type="email" defaultValue={contact?.email ?? ""} className={FIELD} />
                  </Field>
                  <Field label="WhatsApp">
                    <input name="whatsapp" defaultValue={contact?.whatsapp ?? ""} maxLength={50} className={FIELD} />
                  </Field>
                  <Field label="Telegram">
                    <input name="telegram" defaultValue={contact?.telegram ?? ""} maxLength={120} className={FIELD} />
                  </Field>
                  <Field label="Instagram">
                    <input name="instagram" defaultValue={contact?.instagram ?? ""} maxLength={120} className={FIELD} />
                  </Field>
                </div>
              </section>

              <section className="space-y-3.5">
                <h3 className="text-[11.5px] font-medium uppercase tracking-[.04em] text-faint">CRM</h3>
                <div className="grid gap-3.5 sm:grid-cols-2">
                  <Field label="Название карточки">
                    <input name="title" required defaultValue={workspace.lead.title} maxLength={200} className={FIELD} />
                  </Field>
                  <Field label="Источник">
                    <input name="source" defaultValue={workspace.lead.source ?? ""} maxLength={120} className={FIELD} />
                  </Field>
                  {canReadMembers && (
                    <Field label="Ответственный">
                      <select
                        name="responsible_membership_id"
                        defaultValue={workspace.lead.responsible_membership_id ?? ""}
                        className={FIELD}
                      >
                        <option value="">Не назначен</option>
                        {members.map((member) => (
                          <option key={member.membership_id} value={member.membership_id}>
                            {member.full_name || member.email}
                          </option>
                        ))}
                      </select>
                    </Field>
                  )}
                </div>
                <Field label="Примечание">
                  <textarea
                    name="notes"
                    defaultValue={workspace.lead.notes ?? ""}
                    rows={3}
                    maxLength={4000}
                    className={`${FIELD} resize-y`}
                  />
                </Field>

                <dl className="divide-y divide-line rounded-[12px] border border-line px-3 py-1">
                  <Row label="Создан">{formatDateTime(workspace.lead.created_at)}</Row>
                  <Row label="Обновлён">{formatRelative(workspace.lead.updated_at)}</Row>
                  <Row label="Последний контакт">{formatDateTime(workspace.touch.last_touch_at)}</Row>
                  <Row label="Следующий контакт">
                    {formatDateTime(workspace.touch.next_attempt_at ?? workspace.touch.scheduled_for)}
                  </Row>
                  {canReadMembers && (
                    <Row label="Ответственный">
                      {owner ? shortName(owner) : <span className="text-faint">Не назначен</span>}
                    </Row>
                  )}
                  <Row label="ID">
                    <code className="text-[11.5px] text-muted">{workspace.lead.id}</code>
                  </Row>
                </dl>
              </section>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button type="submit" variant="primary" busy={busy}>
                  Сохранить
                </Button>
                <Button
                  variant="danger"
                  className="ml-auto"
                  busy={busy}
                  onClick={() => {
                    if (!window.confirm(`Удалить карточку «${workspace.lead.title}»? Это действие необратимо.`)) return;
                    void guard(async () => {
                      await api(`/leads/${leadId}`, { method: "DELETE" });
                      onUpdated();
                      onClose();
                    }, "Не удалось удалить карточку.");
                  }}
                >
                  <Trash2 size={14} strokeWidth={1.9} />
                  Удалить
                </Button>
              </div>
            </form>
          )}

          {tab === "chat" && (
            <div className="space-y-2">
              {workspace.messages.slice(-40).map((message) => (
                <div
                  key={message.id}
                  className={`max-w-[86%] whitespace-pre-wrap break-words rounded-[16px] px-3 py-2 text-[13px] leading-snug ${
                    message.direction === "OUT"
                      ? "ml-auto rounded-br-[6px] bg-solid text-solid-fg"
                      : "rounded-bl-[6px] bg-panel-subtle text-fg"
                  }`}
                >
                  {message.body}
                  <span
                    className={`mt-1 block text-[10.5px] ${message.direction === "OUT" ? "text-solid-fg/70" : "text-faint"}`}
                  >
                    {formatDateTime(message.occurred_at)}
                  </span>
                </div>
              ))}
              {workspace.messages.length === 0 && (
                <p className="py-10 text-center text-[13px] text-muted">Переписки пока нет.</p>
              )}
            </div>
          )}

          {tab === "history" && (
            <ol className="relative space-y-3 pl-4">
              <span aria-hidden="true" className="absolute inset-y-1 left-[3px] w-px bg-line" />
              {timeline.map((entry) => (
                <li key={entry.id} className="relative">
                  <span aria-hidden="true" className="absolute -left-4 top-[6px] h-[7px] w-[7px] rounded-full bg-line-strong" />
                  <p className="text-[13px] font-medium text-heading">{entry.title}</p>
                  <p className="mt-0.5 text-[12px] leading-snug text-muted">
                    {entry.body || "Без комментария"} · {formatDateTime(entry.at)}
                  </p>
                </li>
              ))}
              {timeline.length === 0 && <p className="py-10 text-center text-[13px] text-muted">Событий пока нет.</p>}
            </ol>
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
            await refresh();
            onUpdated();
          }}
        />
      )}
    </Sheet>
  );
}
