"use client";

import { useCallback, useEffect, useState } from "react";
import { LogOut, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { clearToken, api } from "@/lib/api";

type IntegrationHealth = { provider: string; status: string; last_error: string | null };
type ImportHealth = {
  status: string;
  progress_percent: number;
  current_section: string | null;
  errors: string[];
} | null;
type OrganizationHealth = {
  id: string;
  name: string;
  city: string;
  business_type: string;
  workspace_profile: "IFLOW" | "ALFA" | "HYBRID";
  kasator_enabled: boolean;
  capacity: {
    mode: "TAIL" | "STAGE_INTERVALS";
    can_finish_before_followups: boolean;
    pending_first_contacts: number;
    capacity_before_followup: number;
    horizon_minutes: number;
  } | null;
  integrations: IntegrationHealth[];
  import: ImportHealth;
};
type Overview = { organizations: OrganizationHealth[] };
type EventRow = { id: string; timestamp: string; action: string; source: string; reason: string | null };

function statusTone(status: string): string {
  if (/CONNECTED|COMPLETED|SUCCEEDED/i.test(status)) return "bg-emerald-500/15 text-emerald-300";
  if (/FAILED|ERROR|CANCELLED/i.test(status)) return "bg-rose-500/15 text-rose-300";
  return "bg-amber-500/15 text-amber-200";
}

export default function PlatformAdminPage() {
  const router = useRouter();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState("");
  const [events, setEvents] = useState<{ organization: string; rows: EventRow[] } | null>(null);

  const load = useCallback(async () => {
    try {
      const result = await api<Overview>("/platform-admin/overview");
      setOverview(result);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось загрузить кабинет администратора.");
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  async function setKasator(organization: OrganizationHealth, enabled: boolean) {
    setBusyId(organization.id);
    try {
      await api(`/platform-admin/organizations/${organization.id}/kasator`, {
        method: "PUT",
        body: JSON.stringify({ enabled }),
      });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось изменить состояние Касатора.");
    } finally {
      setBusyId("");
    }
  }

  async function setWorkspaceProfile(
    organization: OrganizationHealth,
    workspace_profile: OrganizationHealth["workspace_profile"],
  ) {
    setBusyId(organization.id);
    try {
      await api(`/platform-admin/organizations/${organization.id}/workspace-profile`, {
        method: "PUT",
        body: JSON.stringify({ profile: workspace_profile }),
      });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось изменить режим организации.");
    } finally {
      setBusyId("");
    }
  }

  async function loadEvents(organization: OrganizationHealth) {
    try {
      setEvents({ organization: organization.name, rows: await api<EventRow[]>(`/platform-admin/organizations/${organization.id}/events`) });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось загрузить журнал.");
    }
  }

  async function deleteOrganization(organization: OrganizationHealth) {
    const confirmed = window.confirm(
      `Удалить организацию «${organization.name}»? Все её данные, интеграции и история будут удалены без восстановления.`,
    );
    if (!confirmed) return;
    setBusyId(organization.id);
    try {
      await api(`/platform-admin/organizations/${organization.id}`, { method: "DELETE" });
      if (events?.organization === organization.name) setEvents(null);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось удалить организацию.");
    } finally {
      setBusyId("");
    }
  }

  return (
    <main className="min-h-dvh bg-[#111114] px-4 py-6 text-slate-100 sm:px-8">
      <div className="mx-auto max-w-7xl">
        <header className="mb-7 flex flex-wrap items-center justify-between gap-3 border-b border-white/10 pb-5">
          <div>
            <p className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase tracking-[.16em] text-sky-300"><ShieldCheck size={16} /> IFlowCRM Platform</p>
            <h1 className="text-2xl font-semibold">Кабинет администратора</h1>
            <p className="mt-1 text-sm text-slate-400">Организации, интеграции, импорт и состояние Касатора.</p>
          </div>
          <div className="flex gap-2">
            <button onClick={() => void load()} className="inline-flex items-center gap-2 rounded-lg border border-white/15 px-3 py-2 text-sm hover:bg-white/5"><RefreshCw size={15} /> Обновить</button>
            <button onClick={() => { clearToken(); router.push("/login"); }} className="inline-flex items-center gap-2 rounded-lg border border-white/15 px-3 py-2 text-sm hover:bg-white/5"><LogOut size={15} /> Выйти</button>
          </div>
        </header>

        {error && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
            <span>{error}</span>
            <button
              type="button"
              onClick={() => {
                clearToken();
                router.push("/login");
              }}
              className="rounded-md border border-rose-300/40 px-3 py-1.5 font-medium text-rose-100 hover:bg-rose-900/50"
            >
              Войти под администратором
            </button>
          </div>
        )}
        {!overview && !error && <p className="py-16 text-center text-slate-400">Загружаем организации…</p>}

        {overview && <section className="overflow-hidden rounded-2xl border border-white/10 bg-[#1a1a1e]">
          <div className="grid grid-cols-[minmax(180px,1.6fr)_100px_100px_minmax(230px,1.2fr)_auto] gap-4 border-b border-white/10 px-5 py-3 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            <span>Организация</span><span>Режим</span><span>Касатор</span><span>Интеграции и импорт</span><span />
          </div>
          {overview.organizations.length === 0 && <p className="p-7 text-slate-400">Зарегистрированных организаций пока нет.</p>}
          {overview.organizations.map((organization) => (
            <article key={organization.id} className="grid grid-cols-[minmax(180px,1.6fr)_100px_100px_minmax(230px,1.2fr)_auto] items-center gap-4 border-b border-white/5 px-5 py-4 last:border-0">
              <div><h2 className="font-medium text-white">{organization.name}</h2><p className="mt-1 text-xs text-slate-500">{organization.city} · {organization.business_type}</p></div>
              <select
                aria-label={`Режим ${organization.name}`}
                value={organization.workspace_profile}
                disabled={busyId === organization.id}
                onChange={(event) => void setWorkspaceProfile(
                  organization,
                  event.target.value as OrganizationHealth["workspace_profile"],
                )}
                className="rounded-md border border-white/15 bg-[#242429] px-2 py-1.5 text-xs text-slate-200 outline-none disabled:opacity-50"
              >
                <option value="IFLOW">IFlowCRM</option>
                <option value="ALFA">AlfaCRM</option>
                <option value="HYBRID">Объединённый</option>
              </select>
              <button disabled={busyId === organization.id || organization.workspace_profile === "ALFA"} onClick={() => void setKasator(organization, !organization.kasator_enabled)} className={`w-fit rounded-md px-2.5 py-1 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${organization.kasator_enabled ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-700 text-slate-300"}`}>{organization.workspace_profile === "ALFA" ? "Недоступен" : organization.kasator_enabled ? "Включён" : "Выключен"}</button>
              <div className="space-y-1.5 text-xs">
                {organization.capacity && (
                  <p className={organization.capacity.mode === "TAIL" ? "text-amber-300" : "text-emerald-300"}>
                    {organization.capacity.mode === "TAIL" ? "Режим хвоста" : "Интервалы этапов"}
                    {` · ${organization.capacity.pending_first_contacts}/${organization.capacity.capacity_before_followup}`}
                  </p>
                )}
                {organization.integrations.length === 0 ? <span className="text-slate-500">Нет интеграций</span> : organization.integrations.map((integration) => <p key={integration.provider} className="text-slate-300"><span className={`mr-1.5 inline-block rounded px-1.5 py-0.5 ${statusTone(integration.status)}`}>{integration.status}</span>{integration.provider}{integration.last_error ? ` · ${integration.last_error}` : ""}</p>)}
                {organization.import && <p className="text-slate-400">Импорт: {organization.import.status} · {organization.import.progress_percent}%{organization.import.current_section ? ` · ${organization.import.current_section}` : ""}</p>}
              </div>
              <div className="flex items-center gap-2">
                <button onClick={() => void loadEvents(organization)} className="rounded-md border border-white/15 px-2.5 py-1.5 text-xs hover:bg-white/5">Журнал</button>
                <button disabled={busyId === organization.id} onClick={() => void deleteOrganization(organization)} aria-label={`Удалить ${organization.name}`} title="Удалить организацию" className="rounded-md border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/10 disabled:opacity-50"><Trash2 size={15} /></button>
              </div>
            </article>
          ))}
        </section>}

        {events && <section className="mt-5 rounded-2xl border border-white/10 bg-[#1a1a1e] p-5"><div className="mb-4 flex justify-between gap-3"><h2 className="font-semibold">Журнал: {events.organization}</h2><button onClick={() => setEvents(null)} className="text-sm text-slate-400 hover:text-white">Закрыть</button></div><div className="space-y-2">{events.rows.length === 0 ? <p className="text-sm text-slate-500">Событий пока нет.</p> : events.rows.map((row) => <p key={row.id} className="rounded-lg bg-white/[.03] px-3 py-2 text-sm"><span className="mr-2 text-slate-500">{new Date(row.timestamp).toLocaleString("ru-RU")}</span>{row.action}{row.reason ? <span className="text-slate-400"> · {row.reason}</span> : null}</p>)}</div></section>}
      </div>
    </main>
  );
}
