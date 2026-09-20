"use client";

import { Loader2, MessageSquare, Mic, RefreshCw, Search, Send, Sparkles, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { TabButton } from "@/components/ui/tab-button";
import { api } from "@/lib/api";
import type { MessageThread, ThreadDetail } from "@/lib/contracts";
import { AiDraftDialog } from "./ai-draft-dialog";

/** Inbound messages arrive by webhook, so the panel has to ask rather than be told. */
const POLL_MS = 15_000;

const CHANNEL_LABELS: Record<string, string> = {
  whatsapp: "WhatsApp",
  instagram: "Instagram",
};

function time(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  return date.toLocaleString("ru-RU", {
    ...(sameDay ? {} : { day: "2-digit", month: "2-digit" }),
    hour: "2-digit",
    minute: "2-digit",
  });
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}

function DialogRow({
  thread,
  active,
  onSelect,
}: {
  thread: MessageThread;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      className={`flex w-full items-start gap-3 border-b border-line px-3 py-3 text-left transition-colors last:border-0 ${
        active ? "bg-selected" : "hover:bg-hovered"
      }`}
    >
      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-subtle text-[11px] font-bold text-muted">
        {initials(thread.name) || "?"}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2">
          <b className="truncate text-[13px] font-semibold text-heading">{thread.name}</b>
          <span className="shrink-0 text-[10px] text-muted">{time(thread.last_occurred_at)}</span>
        </span>
        <span className="mt-0.5 flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate text-[12px] text-muted">
            {thread.last_direction === "OUT" && "Вы: "}
            {thread.last_message}
          </span>
          {thread.needs_reply && (
            <span
              aria-label="Ждёт ответа"
              className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent"
            />
          )}
        </span>
      </span>
    </button>
  );
}

export function MessagesInbox() {
  const router = useRouter();
  const [threads, setThreads] = useState<MessageThread[]>([]);
  const [detail, setDetail] = useState<ThreadDetail | null>(null);
  // Arriving from a board card ("Переписка") preselects that conversation. Read once
  // as the initial value: the panel owns the selection from then on.
  const requestedContact = useSearchParams().get("contact");
  const [selected, setSelected] = useState<string | null>(requestedContact);
  const [channel, setChannel] = useState<string>("");
  const [needsReply, setNeedsReply] = useState(false);
  const [threadFilters, setThreadFilters] = useState({ channel: "", needsReply: false });
  const [search, setSearch] = useState("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [drafting, setDrafting] = useState(false);
  const messagesScroll = useRef<HTMLDivElement>(null);

  const loadThreads = useCallback(async () => {
    const params = new URLSearchParams();
    if (threadFilters.channel) params.set("channel", threadFilters.channel);
    if (threadFilters.needsReply) params.set("needs_reply", "true");
    const query = params.toString();
    setThreads(await api<MessageThread[]>(`/messages/threads${query ? `?${query}` : ""}`));
  }, [threadFilters]);

  const loadDetail = useCallback(async (contactId: string) => {
    const loaded = await api<ThreadDetail>(`/messages/threads/${contactId}`);
    setDetail(loaded);
    // Opening the conversation acknowledges the latest inbound message. Update
    // this list immediately instead of leaving the badge until the next poll.
    setThreads((current) =>
      current.map((thread) =>
        thread.contact_id === contactId ? { ...thread, needs_reply: false } : thread,
      ),
    );
    window.dispatchEvent(new Event("messages:read"));
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setThreadFilters({ channel, needsReply }),
      300,
    );
    return () => window.clearTimeout(timer);
  }, [channel, needsReply]);

  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      try {
        await loadThreads();
        if (!cancelled) setError("");
      } catch (reason) {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : "Не удалось загрузить диалоги.");
        }
      }
    };
    void tick();
    const timer = setInterval(() => void tick(), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [loadThreads]);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    const tick = async () => {
      try {
        await loadDetail(selected);
      } catch (reason) {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : "Не удалось загрузить переписку.");
        }
      }
    };
    void tick();
    const timer = setInterval(() => void tick(), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [selected, loadDetail]);

  useEffect(() => {
    const container = messagesScroll.current;
    if (container) container.scrollTop = container.scrollHeight;
  }, [detail]);

  const channels = useMemo(() => {
    // Only channels that actually carry history are offered as filters.
    return [...new Set(threads.map((thread) => thread.channel))].sort();
  }, [threads]);

  const visible = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return threads;
    return threads.filter((thread) =>
      [thread.name, thread.phone ?? "", thread.last_message]
        .join(" ")
        .toLowerCase()
        .includes(needle),
    );
  }, [threads, search]);

  const waiting = threads.filter((thread) => thread.needs_reply).length;
  // Derived rather than cleared in an effect: while a newly selected thread is still
  // loading, the previous conversation must not be shown under the new name.
  const openThread = selected && detail?.contact.id === selected ? detail : null;

  async function send(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = draft.trim();
    if (!body || !selected || sending) return;
    setSending(true);
    setError("");
    try {
      await api("/messages", {
        method: "POST",
        body: JSON.stringify({
          contact_id: selected,
          body,
          channel: openThread?.reply_channel ?? "whatsapp",
        }),
      });
      setDraft("");
      await Promise.all([loadDetail(selected), loadThreads()]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сообщение не отправлено.");
    } finally {
      setSending(false);
    }
  }

  async function deleteConversation() {
    if (!openThread || sending) return;
    if (!window.confirm(`Удалить переписку с «${openThread.contact.name}»? Карточка клиента останется.`)) return;
    setSending(true);
    setError("");
    try {
      await api(`/messages/threads/${openThread.contact.id}`, { method: "DELETE" });
      setDetail(null);
      setSelected(null);
      await loadThreads();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось удалить переписку.");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="flex h-[calc(100dvh-92px)] min-h-0 gap-4 md:h-[calc(100dvh-112px)]">
      <aside
        className={`flex w-full min-w-0 flex-col rounded-2xl border border-line bg-panel md:w-[320px] md:shrink-0 ${
          selected ? "hidden md:flex" : "flex"
        }`}
      >
        <div className="shrink-0 space-y-2.5 border-b border-line p-3">
          <label className="flex items-center gap-2 rounded-[10px] border border-line bg-subtle px-2.5 py-2">
            <Search size={14} className="shrink-0 text-muted" />
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              type="search"
              placeholder="Имя, телефон или текст"
              className="w-full bg-transparent text-[12px] text-fg outline-none placeholder:text-muted"
            />
          </label>
          <div className="flex flex-wrap gap-1.5">
            <TabButton active={channel === ""} onClick={() => setChannel("")}>
              Все
            </TabButton>
            {channels.map((item) => (
              <TabButton key={item} active={channel === item} onClick={() => setChannel(item)}>
                {CHANNEL_LABELS[item] ?? item}
              </TabButton>
            ))}
            <TabButton active={needsReply} onClick={() => setNeedsReply((on) => !on)}>
              Нужен ответ
              <span className="rounded-full bg-subtle px-1.5 text-[10px]">{waiting}</span>
            </TabButton>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {visible.length === 0 ? (
            <p className="px-4 py-10 text-center text-[12px] text-muted">
              {threads.length === 0
                ? "Диалогов пока нет. Они появятся, как только клиент напишет в подключённый канал."
                : "Ничего не найдено."}
            </p>
          ) : (
            visible.map((thread) => (
              <DialogRow
                key={thread.contact_id}
                thread={thread}
                active={thread.contact_id === selected}
                onSelect={() => setSelected(thread.contact_id)}
              />
            ))
          )}
        </div>
      </aside>

      <section
        className={`min-h-0 min-w-0 flex-1 flex-col rounded-2xl border border-line bg-panel ${
          selected ? "flex" : "hidden md:flex"
        }`}
      >
        {openThread ? (
          <>
            <header className="flex shrink-0 items-center gap-3 border-b border-line px-4 py-3">
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="rounded-lg px-2 py-1 text-[13px] text-muted hover:bg-hovered md:hidden"
              >
                ←
              </button>
              <button
                type="button"
                onClick={() => router.push(`/leads?contact=${openThread.contact.id}`)}
                title="Открыть лида в воронке"
                className="flex min-w-0 items-center gap-3 rounded-xl text-left outline-none hover:bg-hovered focus-visible:ring-2 focus-visible:ring-accent"
              >
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-subtle text-[11px] font-bold text-muted">
                  {initials(openThread.contact.name) || "?"}
                </span>
                <span className="min-w-0 pr-1">
                  <b className="block truncate text-[14px] font-semibold text-heading hover:text-accent">
                    {openThread.contact.name}
                  </b>
                  <span className="block truncate text-[11px] text-muted">
                    {openThread.reply_channel === "instagram"
                      ? `Instagram: @${String(openThread.contact.instagram ?? "").replace(/^@/, "") || "клиент"}`
                      : openThread.contact.phone ?? "Номер не указан"}
                  </span>
                </span>
              </button>
              <button
                type="button"
                onClick={() => void loadDetail(openThread.contact.id)}
                aria-label="Обновить переписку"
                className="ml-auto rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
              >
                <RefreshCw size={15} />
              </button>
              <button
                type="button"
                onClick={() => void deleteConversation()}
                disabled={sending}
                title="Удалить переписку"
                aria-label="Удалить переписку"
                className="rounded-lg p-2 text-muted hover:bg-danger-soft hover:text-danger disabled:opacity-50"
              >
                <Trash2 size={15} />
              </button>
            </header>

            <div
              ref={messagesScroll}
              className="min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain p-4"
            >
              {openThread.messages.map((message) => (
                <div
                  key={message.id}
                  className={`max-w-[78%] whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed ${
                    message.direction === "OUT"
                      ? "ml-auto bg-solid text-solid-fg"
                      : "border border-line bg-subtle text-fg"
                  }`}
                >
                  {message.media_type === "voice" && (
                    <span
                      className={`mb-1 flex items-center gap-1 text-[11px] font-semibold ${
                        message.direction === "OUT" ? "opacity-75" : "text-muted"
                      }`}
                    >
                      <Mic size={12} /> Голосовое · расшифровка
                    </span>
                  )}
                  {message.body}
                  <span
                    className={`mt-1 block text-[10px] ${
                      message.direction === "OUT" ? "opacity-60" : "text-muted"
                    }`}
                  >
                    {time(message.occurred_at)}
                  </span>
                </div>
              ))}
            </div>

            {error && (
              <p className="mx-4 mb-2 rounded-xl border border-danger-border bg-danger-soft p-2.5 text-[12px] text-danger">
                {error}
              </p>
            )}

            <form onSubmit={send} className="flex shrink-0 gap-2 border-t border-line p-3">
              <button
                type="button"
                onClick={() => setDrafting(true)}
                title="Подготовить сообщение ИИ"
                aria-label="Подготовить сообщение ИИ"
                className="shrink-0 rounded-xl border border-line px-3 text-accent transition-colors hover:bg-hovered"
              >
                <Sparkles size={17} />
              </button>
              <input
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                disabled={sending}
                placeholder="Сообщение клиенту…"
                autoComplete="off"
                className="min-w-0 flex-1 rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none placeholder:text-muted focus:border-line-strong"
              />
              <button
                type="submit"
                disabled={sending || !draft.trim()}
                aria-label="Отправить"
                className="rounded-xl bg-solid px-3.5 text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-50"
              >
                {sending ? <Loader2 className="animate-spin" size={17} /> : <Send size={17} />}
              </button>
            </form>

            {drafting && (
              <AiDraftDialog
                contactId={openThread.contact.id}
                contactName={openThread.contact.name}
                onClose={() => setDrafting(false)}
                onSent={() => {
                  void loadDetail(openThread.contact.id);
                  void loadThreads();
                }}
              />
            )}
          </>
        ) : (
          <div className="grid flex-1 place-items-center p-8 text-center">
            <div className="max-w-sm">
              <MessageSquare size={26} className="mx-auto text-muted" />
              <b className="mt-4 block text-[15px] text-heading">Выберите диалог</b>
              <p className="mt-2 text-[13px] leading-relaxed text-muted">
                Слева — переписка по всем подключённым каналам. Ответ уходит клиенту из того же
                канала, в котором он написал.
              </p>
              {error && <p className="mt-4 text-[12px] text-danger">{error}</p>}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
