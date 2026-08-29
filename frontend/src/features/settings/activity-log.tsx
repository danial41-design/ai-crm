"use client";

import { ScrollText } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import { AutopilotActivityLog } from "./autopilot-activity-log";
import { DraftQueue } from "./draft-queue";

type Execution = {
  id: string;
  trigger_event: string;
  state: string;
  scheduled_at: string;
  finished_at: string | null;
  attempts: number;
  error: { code: string; message: string } | null;
};

/** Failed and skipped runs are shown alongside successful ones — a log that
    hides its failures is worse than no log. */
const STATE_TONE: Record<string, string> = {
  COMPLETED: "border-accent-border bg-accent-soft text-accent",
  FAILED: "border-danger-border bg-danger-soft text-danger",
  SKIPPED: "border-warn-border bg-warn-soft text-warn",
};

export function ActivityLog() {
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setExecutions(await api<Execution[]>("/automations/executions?limit=50"));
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
    <div className="space-y-4">
      <DraftQueue />
      <AutopilotActivityLog />

      <Panel className="overflow-hidden">
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
          <div>
            <h2 className="text-[15px] font-bold text-heading">Журнал событий</h2>
            <p className="mt-1 text-[12px] text-muted">
              Запуски автоматизаций: плановые, выполненные, пропущенные и упавшие.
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

        {!error && executions.length === 0 && (
          <div className="p-5">
            <EmptyState
              icon={ScrollText}
              title="Событий пока нет"
              hint="Здесь появятся запуски автоматизаций, как только сработает первый триггер."
            />
          </div>
        )}

        {executions.map((execution) => (
          <div
            key={execution.id}
            className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3 last:border-0"
          >
            <div className="min-w-0">
              <b className="block truncate text-[13px] font-semibold text-heading">
                {execution.trigger_event}
              </b>
              <p className="mt-0.5 text-[11px] text-muted">
                {new Date(execution.finished_at ?? execution.scheduled_at).toLocaleString("ru-RU")}
                {execution.attempts > 1 && ` · попыток: ${execution.attempts}`}
                {execution.error && ` · ${execution.error.code}`}
              </p>
            </div>
            <span
              className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                STATE_TONE[execution.state] ?? "border-line bg-subtle text-muted"
              }`}
            >
              {execution.state}
            </span>
          </div>
        ))}
      </Panel>
    </div>
  );
}
