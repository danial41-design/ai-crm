"use client";

import { useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { TabButton } from "@/components/ui/tab-button";
import { api } from "@/lib/api";
import type { OrganizationSummary } from "@/lib/contracts";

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

type AnalyticsCapabilities = { sales: boolean; kasator_analytics: boolean };
type SalesAnalytics = {
  available: boolean;
  reason?: string;
  active_clients?: number;
  payments?: number;
  lessons?: number;
  groups?: number;
};
type KasatorAnalytics = {
  available: boolean;
  reason?: string;
  first_contacts?: number;
  reminders?: number;
  sent?: number;
  drafted?: number;
  duplicate_pauses?: number;
};
type AnalyticsScope = "iflow" | "sales" | "kasator";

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
  const [sales, setSales] = useState<SalesAnalytics | null>(null);
  const [kasator, setKasator] = useState<KasatorAnalytics | null>(null);
  const [scope, setScope] = useState<AnalyticsScope>("iflow");
  const [profile, setProfile] = useState<OrganizationSummary["workspace_profile"]>("HYBRID");
  const [capabilities, setCapabilities] = useState<AnalyticsCapabilities>({ sales: false, kasator_analytics: false });
  const [error, setError] = useState("");

  useEffect(() => {
    void Promise.all([
      api<OrganizationSummary>("/organizations/current"),
      api<AnalyticsCapabilities>("/analytics/capabilities"),
    ]).then(([organization, nextCapabilities]) => {
      setProfile(organization.workspace_profile);
      setCapabilities(nextCapabilities);
      if (organization.workspace_profile !== "IFLOW" && nextCapabilities.sales) setScope("sales");
    }).catch((reason) => setError(reason instanceof Error ? reason.message : "Не удалось загрузить настройки аналитики."));
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        if (scope === "sales") {
          setSales(await api<SalesAnalytics>(`/analytics/sales?days=${days}`));
        } else if (scope === "kasator") {
          setKasator(await api<KasatorAnalytics>(`/analytics/kasator?days=${days}`));
        } else {
          setData(await api<Analytics>(`/analytics?days=${days}`));
        }
        setError("");
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить аналитику.");
      }
    })();
  }, [days, scope]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5">
        {PERIODS.map(([label, value]) => (
          <TabButton key={value} active={value === days} onClick={() => setDays(value)}>
            {label}
          </TabButton>
        ))}
      </div>

      {profile === "HYBRID" && (
        <div className="flex flex-wrap gap-1.5 border-t border-line pt-4">
          <TabButton active={scope === "sales"} onClick={() => setScope("sales")}>
            Аналитика продаж
          </TabButton>
          <TabButton
            active={scope === "kasator"}
            disabled={!capabilities.kasator_analytics}
            onClick={() => setScope("kasator")}
          >
            Аналитика касатора
          </TabButton>
          {!capabilities.kasator_analytics && (
            <p className="self-center text-[12px] text-muted">Нужны подключённые AlfaCRM и WhatsApp.</p>
          )}
        </div>
      )}

      {error && (
        <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
          {error}
        </p>
      )}

      {scope === "iflow" && data && (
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

      {scope === "sales" && sales && (
        sales.available ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ["Активные клиенты", String(sales.active_clients ?? 0)],
              ["Импортированные оплаты", String(sales.payments ?? 0)],
              ["Уроки", String(sales.lessons ?? 0)],
              ["Группы", String(sales.groups ?? 0)],
            ].map(([label, value]) => (
              <Panel key={label} className="px-4 py-3.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</p>
                <p className="mt-2 text-[26px] font-extrabold leading-none text-heading">{value}</p>
              </Panel>
            ))}
          </div>
        ) : <Panel className="p-5 text-[13px] text-muted">{sales.reason}</Panel>
      )}

      {scope === "kasator" && kasator && (
        kasator.available ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {[
              ["Первые касания", String(kasator.first_contacts ?? 0)],
              ["Напоминания", String(kasator.reminders ?? 0)],
              ["Отправлено", String(kasator.sent ?? 0)],
              ["Черновики", String(kasator.drafted ?? 0)],
              ["Защищённые дубли", String(kasator.duplicate_pauses ?? 0)],
            ].map(([label, value]) => (
              <Panel key={label} className="px-4 py-3.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</p>
                <p className="mt-2 text-[26px] font-extrabold leading-none text-heading">{value}</p>
              </Panel>
            ))}
          </div>
        ) : <Panel className="p-5 text-[13px] text-muted">{kasator.reason}</Panel>
      )}
    </div>
  );
}
