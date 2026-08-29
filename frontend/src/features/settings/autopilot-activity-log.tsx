"use client";

import { ChevronDown, ChevronUp, MessagesSquare } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";

type Activity = {
  id: string;
  lead_id: string | null;
  phone: string | null;
  stage: string;
  goal: string;
  strategy: string[];
  conditions: string[];
  instructions: string;
  reply: string | null;
  outcome: string;
  timestamp: string;
};

const OUTCOME_LABEL: Record<string, string> = {
  sent: "отправлено",
  drafted: "черновик",
  handled: "отвечено",
  "no reply": "без ответа",
};

export function AutopilotActivityLog() {
  const [entries, setEntries] = useState<Activity[]>([]);
  const [error, setError] = useState("");
  const [openId, setOpenId] = useState("");

  const load = useCallback(async () => {
    try {
      setEntries(await api<Activity[]>("/autopilot/activity?limit=50"));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить журнал.");
    }
  }, []);

  useEffect(() => {
    void (async () => {
      await load();
    })();
  }, [load]);

  return (
    <Panel className="overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-[15px] font-bold text-heading">Что делал автопилот</h2>
          <p className="mt-1 text-[12px] text-muted">
            Каждый ответ и касание ИИ: какой номер, какая стратегия, какие условия
            сработали и какой промпт ушёл модели.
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

      {!error && entries.length === 0 && (
        <div className="p-5">
          <EmptyState
            icon={MessagesSquare}
            title="Пока нет активности"
            hint="Здесь появится каждое действие автопилота, как только он ответит клиенту или напишет первым."
          />
        </div>
      )}

      {entries.map((entry) => {
        const isOpen = openId === entry.id;
        return (
          <div key={entry.id} className="border-b border-line last:border-0">
            <button
              type="button"
              onClick={() => setOpenId(isOpen ? "" : entry.id)}
              className="flex w-full flex-wrap items-center justify-between gap-3 px-5 py-3 text-left transition-colors hover:bg-selected"
            >
              <div className="min-w-0">
                <b className="block truncate text-[13px] font-semibold text-heading">
                  {entry.phone ?? "Номер неизвестен"} · {entry.stage}
                </b>
                <p className="mt-0.5 truncate text-[11px] text-muted">
                  {new Date(entry.timestamp).toLocaleString("ru-RU")}
                  {entry.reply && ` · «${entry.reply.slice(0, 60)}${entry.reply.length > 60 ? "…" : ""}»`}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span className="rounded-full border border-accent-border bg-accent-soft px-2.5 py-1 text-[11px] font-semibold text-accent">
                  {OUTCOME_LABEL[entry.outcome] ?? entry.outcome}
                </span>
                {isOpen ? <ChevronUp size={16} className="text-muted" /> : <ChevronDown size={16} className="text-muted" />}
              </div>
            </button>

            {isOpen && (
              <div className="space-y-3 border-t border-line bg-subtle px-5 py-4 text-[12px]">
                <div>
                  <span className="font-semibold text-fg">Цель этапа: </span>
                  <span className="text-muted">{entry.goal || "—"}</span>
                </div>
                {entry.strategy.length > 0 && (
                  <div>
                    <span className="font-semibold text-fg">Стратегия: </span>
                    <span className="text-muted">{entry.strategy.join("; ")}</span>
                  </div>
                )}
                <div>
                  <span className="font-semibold text-fg">Условия, которые сработали:</span>
                  <ul className="mt-1 list-inside list-disc space-y-0.5 text-muted">
                    {entry.conditions.map((condition, index) => (
                      <li key={index}>{condition}</li>
                    ))}
                  </ul>
                </div>
                {entry.reply && (
                  <div>
                    <span className="font-semibold text-fg">Итоговое сообщение:</span>
                    <p className="mt-1 whitespace-pre-wrap rounded-lg border border-line bg-subtle p-2.5 text-fg">
                      {entry.reply}
                    </p>
                  </div>
                )}
                <details className="rounded-lg border border-line">
                  <summary className="cursor-pointer px-2.5 py-1.5 text-[11px] font-semibold text-muted">
                    Точный промпт, отправленный модели
                  </summary>
                  <pre className="max-h-64 overflow-auto whitespace-pre-wrap border-t border-line p-2.5 text-[11px] text-muted">
                    {entry.instructions}
                  </pre>
                </details>
              </div>
            )}
          </div>
        );
      })}
    </Panel>
  );
}
