"use client";

import { useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { TabButton } from "@/components/ui/tab-button";
import { api } from "@/lib/api";

type Analytics = {
  period: { days: number; from: string; to: string };
  new_leads: number;
  pipeline_value: string;
  deals: number;
  won_deals: number;
  lost_deals: number;
  revenue: string;
  conversion: number;
  average_deal: string;
  overdue_tasks: number;
  data_freshness: string;
};

const PERIODS: ReadonlyArray<readonly [string, number]> = [
  ["7 дней", 7],
  ["30 дней", 30],
  ["90 дней", 90],
];

function money(value: string): string {
  return Number(value).toLocaleString("ru-RU", { maximumFractionDigits: 0 });
}

/** Only measured, tenant-scoped values are shown — nothing here is inferred. */
function metricsOf(data: Analytics): ReadonlyArray<readonly [string, string]> {
  return [
    ["Новые лиды", String(data.new_leads)],
    ["Сумма воронки", money(data.pipeline_value)],
    ["Сделки", String(data.deals)],
    ["Выиграно", String(data.won_deals)],
    ["Проиграно", String(data.lost_deals)],
    ["Конверсия", `${data.conversion}%`],
    ["Выручка", money(data.revenue)],
    ["Средний чек", money(data.average_deal)],
    ["Просроченные задачи", String(data.overdue_tasks)],
  ];
}

export function AnalyticsOverview() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Analytics | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        setData(await api<Analytics>(`/analytics?days=${days}`));
        setError("");
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить аналитику.");
      }
    })();
  }, [days]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5">
        {PERIODS.map(([label, value]) => (
          <TabButton key={value} active={value === days} onClick={() => setDays(value)}>
            {label}
          </TabButton>
        ))}
      </div>

      {error && (
        <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
          {error}
        </p>
      )}

      {data && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {metricsOf(data).map(([label, value]) => (
              <Panel key={label} className="px-4 py-3.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">
                  {label}
                </p>
                <p className="mt-2 text-[26px] font-extrabold leading-none text-heading">{value}</p>
              </Panel>
            ))}
          </div>

          <Panel className="p-5">
            <h2 className="text-[15px] font-bold text-heading">Граница интерпретации AI</h2>
            <p className="mt-2 max-w-3xl text-[13px] leading-relaxed text-muted">
              AI объясняет причины только по этим метрикам, всегда называет период и отделяет
              измеренный факт от предположения. Данные за {data.period.days} дн., обновлены{" "}
              {new Date(data.data_freshness).toLocaleString("ru-RU")}.
            </p>
          </Panel>
        </>
      )}
    </div>
  );
}
