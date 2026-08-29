"use client";

import { Check, Loader2, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";

type Draft = {
  id: string;
  lead_id: string;
  contact_id: string;
  contact_name: string;
  contact_phone: string | null;
  lead_title: string;
  body: string;
  kind: "first_contact" | "reminder";
  status: string;
  created_at: string;
  attachment_title: string | null;
};

const KIND_LABEL: Record<Draft["kind"], string> = {
  first_contact: "первый контакт",
  reminder: "напоминание",
};

export function DraftQueue() {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState("");
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setDrafts(await api<Draft[]>("/autopilot/drafts"));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить черновики.");
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      await load();
    })();
  }, [load]);

  async function resolve(id: string, action: "send" | "reject") {
    setBusyId(id);
    setError("");
    try {
      await api(`/autopilot/drafts/${id}/${action}`, { method: "POST" });
      setDrafts((current) => current.filter((draft) => draft.id !== id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось выполнить действие.");
    } finally {
      setBusyId("");
    }
  }

  if (!loaded) {
    return (
      <Panel className="flex min-h-24 items-center justify-center gap-2 text-[13px] text-muted">
        <Loader2 className="animate-spin" size={16} />
        Загружаем черновики…
      </Panel>
    );
  }

  return (
    <Panel className="overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-[15px] font-bold text-heading">Черновики автопилота</h2>
          <p className="mt-1 text-[12px] text-muted">
            Сообщения, которые ИИ подготовил, но не отправил — включено в Настройки → Общие →
            «Только черновики».
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-[10px] border border-line px-3 py-1.5 text-[12px] font-semibold text-muted transition-colors hover:bg-selected hover:text-fg"
        >
          Обновить
        </button>
      </div>

      {error && <p className="px-5 py-4 text-[13px] text-danger">{error}</p>}

      {!error && drafts.length === 0 && (
        <div className="p-5">
          <EmptyState
            icon={Sparkles}
            title="Черновиков нет"
            hint="Здесь появятся сообщения, которые ИИ подготовил для клиентов и ждут вашего подтверждения."
          />
        </div>
      )}

      {drafts.map((draft) => (
        <div key={draft.id} className="border-b border-line px-5 py-4 last:border-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <b className="truncate text-[13px] font-semibold text-heading">
                {draft.contact_name || draft.lead_title}
              </b>
              {draft.contact_phone && (
                <span className="ml-2 text-[12px] text-muted">{draft.contact_phone}</span>
              )}
            </div>
            <span className="rounded-full border border-accent-border bg-accent-soft px-2.5 py-0.5 text-[11px] font-semibold text-accent">
              {KIND_LABEL[draft.kind]}
            </span>
          </div>
          <p className="mt-2 whitespace-pre-wrap rounded-xl border border-line bg-subtle p-3 text-[13px] text-fg">
            {draft.body}
          </p>
          {draft.attachment_title && (
            <p className="mt-1.5 text-[12px] text-muted">
              📎 Вместе с файлом «{draft.attachment_title}»
            </p>
          )}
          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              disabled={busyId === draft.id}
              onClick={() => void resolve(draft.id, "send")}
              className="inline-flex items-center gap-1.5 rounded-[10px] bg-solid px-3 py-1.5 text-[12px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60"
            >
              {busyId === draft.id ? <Loader2 className="animate-spin" size={14} /> : <Check size={14} />}
              Отправить
            </button>
            <button
              type="button"
              disabled={busyId === draft.id}
              onClick={() => void resolve(draft.id, "reject")}
              className="inline-flex items-center gap-1.5 rounded-[10px] border border-line px-3 py-1.5 text-[12px] font-semibold text-muted transition-colors hover:bg-selected hover:text-fg disabled:opacity-60"
            >
              <X size={14} />
              Отклонить
            </button>
            <span className="ml-auto text-[11px] text-muted">
              {new Date(draft.created_at).toLocaleString("ru-RU")}
            </span>
          </div>
        </div>
      ))}
    </Panel>
  );
}
