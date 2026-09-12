"use client";

import { Loader2, LogOut, Save } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api, logout } from "@/lib/api";
import type { FollowupDefaults } from "@/lib/contracts";

type AutopilotSettings = FollowupDefaults & {
  business_context: string;
  ai_enabled: boolean;
  active_hours: [number, number] | null;
  send_pause_min_minutes: number;
  send_pause_max_minutes: number;
  drafts_only: boolean;
  reply_after_inbound_seconds: number;
};

type Organization = {
  id: string;
  name: string;
  country: string;
  city: string;
  timezone: string;
  currency: string;
  business_type: string;
  ai_sender_name: string;
  autopilot: AutopilotSettings;
  workspace_profile: "IFLOW" | "ALFA" | "HYBRID";
};

type Me = { roles: string[]; permissions: string[] };

const numberInput =
  "w-16 rounded-lg border border-line bg-subtle px-2 py-1 text-[13px] text-fg outline-none focus:border-line-strong";

function OrganizationPanel({
  initial,
  canEdit,
  onSaved,
}: {
  initial: Organization;
  canEdit: boolean;
  onSaved: (organization: Organization) => void;
}) {
  const [values, setValues] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [editing, setEditing] = useState(false);
  const fields: Array<{ key: keyof Pick<Organization, "name" | "country" | "city" | "timezone" | "currency" | "business_type">; label: string; hint?: string }> = [
    { key: "name", label: "Название" },
    { key: "country", label: "Страна", hint: "Например: KZ" },
    { key: "city", label: "Город" },
    { key: "timezone", label: "Часовой пояс", hint: "Например: Asia/Almaty" },
    { key: "currency", label: "Валюта", hint: "Например: KZT" },
    { key: "business_type", label: "Тип бизнеса" },
  ];

  async function save() {
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      const result = await api<Organization>("/organizations/current", {
        method: "PUT",
        body: JSON.stringify({
          name: values.name,
          country: values.country.toUpperCase(),
          city: values.city,
          timezone: values.timezone,
          currency: values.currency.toUpperCase(),
          business_type: values.business_type,
          ai_sender_name: values.ai_sender_name.trim(),
        }),
      });
      setValues(result);
      onSaved(result);
      setSaved(true);
      setEditing(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить данные компании.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel className="p-5">
      <h2 className="text-[15px] font-bold text-heading">Компания</h2>
      <p className="mt-1 text-[12px] text-muted">
        {canEdit ? "Данные компании используются в настройках и сообщениях ИИ." : "Только владелец компании может менять эти данные."}
      </p>
      {!editing ? (
        <>
          <dl className="mt-4 space-y-2 text-[13px]">
            {fields.map(({ key, label }) => (
              <div key={key} className="flex items-center justify-between gap-4 border-b border-line pb-2 last:border-0">
                <dt className="text-muted">{label}</dt>
                <dd className="text-right font-semibold text-fg">{values[key]}</dd>
              </div>
            ))}
            <div className="flex items-center justify-between gap-4 border-b border-line pb-2 last:border-0">
              <dt className="text-muted">Ваше имя для сообщений ИИ</dt>
              <dd className="text-right font-semibold text-fg">{values.ai_sender_name || "Не указано"}</dd>
            </div>
          </dl>
          {canEdit && (
            <button type="button" onClick={() => setEditing(true)} className="mt-4 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover">
              Редактировать данные
            </button>
          )}
        </>
      ) : (
        <div className="mt-3 space-y-3">
          {fields.map(({ key, label, hint }) => (
            <label key={key} className="block">
              <span className="text-[12px] text-muted">{label}</span>
              <input
                value={values[key]}
                disabled={!canEdit || busy}
                placeholder={hint}
                onChange={(event) => setValues((current) => ({ ...current, [key]: event.target.value }))}
                className="mt-1 w-full rounded-lg border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none focus:border-line-strong disabled:cursor-not-allowed disabled:opacity-70"
              />
            </label>
          ))}
          <label className="block">
            <span className="text-[12px] text-muted">Ваше имя для сообщений ИИ</span>
            <input
              value={values.ai_sender_name}
              disabled={!canEdit || busy}
              maxLength={80}
              placeholder="Например: Даниял"
              onChange={(event) => setValues((current) => ({ ...current, ai_sender_name: event.target.value }))}
              className="mt-1 w-full rounded-lg border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none focus:border-line-strong disabled:cursor-not-allowed disabled:opacity-70"
            />
            <span className="mt-1 block text-[11px] text-muted">ИИ может представиться этим именем один раз в первом сообщении. Оставьте пустым, если представляться не нужно.</span>
          </label>
        </div>
      )}
      {error && <p className="mt-3 text-[12px] text-danger">{error}</p>}
      {saved && !error && <p className="mt-3 text-[12px] text-accent">Сохранено.</p>}
      {canEdit && editing && (
        <button type="button" onClick={() => void save()} disabled={busy} className="mt-4 inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60">
          {busy ? <Loader2 className="animate-spin" size={16} /> : <Save size={16} />}
          Сохранить данные компании
        </button>
      )}
    </Panel>
  );
}

function AutopilotPanel({
  initial,
  canEdit,
}: {
  initial: AutopilotSettings;
  canEdit: boolean;
}) {
  const [settings, setSettings] = useState<AutopilotSettings>(initial);
  const [progressiveText, setProgressiveText] = useState(
    (initial.progressive_intervals_days ?? [1, 3, 7, 15, 31, 63, 99]).join(", "),
  );
  const [activeHoursEnabled, setActiveHoursEnabled] = useState(initial.active_hours !== null);
  const [from, setFrom] = useState(initial.active_hours?.[0] ?? 9);
  const [to, setTo] = useState(initial.active_hours?.[1] ?? 20);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  async function save() {
    if (busy) return;
    const parts = progressiveText.split(/[,;\s]+/).filter(Boolean);
    const progressive = parts.map(Number);
    if (!parts.length || parts.length > 20 || parts.some((part) => !/^\d+$/.test(part)) ||
      progressive.some((day, index) => day < 1 || day > 99 || (index > 0 && day <= progressive[index - 1]))) {
      setError("Прогрессивные интервалы: возрастающие целые дни от 1 до 99, через запятую.");
      return;
    }
    setBusy(true);
    setError("");
    setSaved(false);
    const payload: AutopilotSettings = {
      ...settings,
      active_hours: activeHoursEnabled ? [from, to] : null,
      progressive_intervals_days: progressive,
    };
    try {
      const result = await api<AutopilotSettings>("/organizations/current/autopilot", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      setSettings(result);
      setSaved(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить настройки.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel className="p-5">
      <h2 className="text-[15px] font-bold text-heading">Автопилот ИИ</h2>
      <p className="mt-1 text-[12px] text-muted">
        Общий предохранитель для всех этапов: часы, когда ИИ может писать первым, и пауза
        между самостоятельными отправками, чтобы рассылка по большой базе не ушла одним
        всплеском.
      </p>

      <div className="mt-4 space-y-4">
        <section className="space-y-2 rounded-xl border border-line p-4">
          <h3 className="text-[14px] font-bold text-heading">Касания и очередь</h3>
          <p className="text-[12px] text-muted">
            Новые лиды обрабатываются по очереди с приоритетом первого сообщения.
            Часть очереди резервируется для повторных касаний, чтобы старые клиенты не терялись.
            Если лимит очереди исчерпан, следующая попытка переносится на день.
            Исходный срок и следующая попытка видны в карточке клиента.
          </p>
          <p className="text-[12px] text-muted">
            Инициативные сообщения отправляются только в часы, указанные здесь.
            Автоответчик работает 24/7: эти часы и паузы между отправками не ограничивают
            ответы на входящие сообщения. Выключенный ИИ, отказ клиента и остановка
            диалога по сценарию по-прежнему блокируют ответы.
          </p>
        </section>
        <div>
          <label className="text-[13px] font-semibold text-fg">Основной промпт</label>
          <p className="mt-1 text-[12px] text-muted">
            Чем занимается бизнес и что вы хотите продать — своими словами. ИИ учитывает
            это в каждом сообщении: первом касании, напоминании и ответе клиенту, наравне
            с настройками этапа.
          </p>
          <textarea
            value={settings.business_context}
            disabled={!canEdit}
            onChange={(event) =>
              setSettings((s) => ({ ...s, business_context: event.target.value }))
            }
            maxLength={4000}
            rows={5}
            placeholder="Например: стоматологическая клиника, продаём консультацию и лечение..."
            className="mt-2 w-full rounded-lg border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none focus:border-line-strong"
          />
        </div>

        <section className="rounded-xl border border-line p-4">
          <label className="flex flex-wrap items-center gap-2 text-[13px] font-semibold text-fg">
            После сообщения клиента подождать
            <input
              type="number"
              min={0}
              max={120}
              value={settings.reply_after_inbound_seconds}
              disabled={!canEdit}
              onChange={(event) =>
                setSettings((current) => ({
                  ...current,
                  reply_after_inbound_seconds: Number(event.target.value),
                }))
              }
              className={numberInput}
            />
            секунд перед ответом ИИ
          </label>
          <p className="mt-2 text-[12px] text-muted">
            Если клиент отправляет несколько коротких сообщений подряд, отсчёт начинается
            заново после каждого. ИИ ответит один раз, когда клиент перестанет дописывать,
            и увидит всю цепочку сообщений. «0» — отвечать сразу.
          </p>
        </section>

        <label className="flex items-center gap-2 text-[13px] font-semibold text-fg">
          <input
            type="checkbox"
            checked={settings.ai_enabled}
            disabled={!canEdit}
            onChange={(event) => setSettings((s) => ({ ...s, ai_enabled: event.target.checked }))}
          />
          Автопилот включён
        </label>
        {!settings.ai_enabled && (
          <p className="rounded-lg border border-warn-border bg-warn-soft p-2.5 text-[12px] text-warn">
            ИИ не будет ни отвечать клиентам, ни писать первым, пока выключено — независимо от
            настроек этапов.
          </p>
        )}

        <div>
          <label className="flex items-center gap-2 text-[13px] font-semibold text-fg">
            <input
              type="checkbox"
              checked={activeHoursEnabled}
              disabled={!canEdit}
              onChange={(event) => setActiveHoursEnabled(event.target.checked)}
            />
            Инициативные сообщения только в заданные часы
          </label>
          {activeHoursEnabled && (
            <div className="mt-2 flex items-center gap-2 pl-6 text-[12px] text-muted">
              <span>с</span>
              <input
                type="number"
                min={0}
                max={23}
                value={from}
                disabled={!canEdit}
                onChange={(event) => setFrom(Number(event.target.value))}
                className={numberInput}
              />
              <span>до</span>
              <input
                type="number"
                min={0}
                max={23}
                value={to}
                disabled={!canEdit}
                onChange={(event) => setTo(Number(event.target.value))}
                className={numberInput}
              />
              <span>— не влияет на ответы клиенту, который пишет сам</span>
            </div>
          )}
        </div>

        <div>
          <p className="text-[13px] font-semibold text-fg">
            Пауза между самостоятельными отправками
          </p>
          <div className="mt-2 flex items-center gap-2 text-[12px] text-muted">
            от
            <input
              type="number"
              min={0}
              value={settings.send_pause_min_minutes}
              disabled={!canEdit}
              onChange={(event) =>
                setSettings((s) => ({ ...s, send_pause_min_minutes: Number(event.target.value) }))
              }
              className={numberInput}
            />
            до
            <input
              type="number"
              min={0}
              value={settings.send_pause_max_minutes}
              disabled={!canEdit}
              onChange={(event) =>
                setSettings((s) => ({ ...s, send_pause_max_minutes: Number(event.target.value) }))
              }
              className={numberInput}
            />
            минут
          </div>
        </div>

        <section className="space-y-3 rounded-xl border border-line p-4">
          <h3 className="text-[14px] font-bold text-heading">Действия ИИ после сценария</h3>
          <p className="text-[12px] text-muted">
            Общие значения для всех этапов вашей компании. Применяются при следующем
            срабатывании сценария; уже начатая цепочка сохраняет свои сроки.
          </p>
          <label className="flex flex-wrap items-center gap-2 text-[13px]">
            «Написать через X минут»: X =
            <input type="number" min={1} max={10080} disabled={!canEdit}
              value={settings.followup_delay_minutes}
              onChange={(event) => setSettings((s) => ({ ...s, followup_delay_minutes: Number(event.target.value) }))}
              className={numberInput} /> мин.
          </label>
          <p className="text-[12px] text-muted">Ждём ответ X минут. Дальнейшие повторы выбираются в сценарии: по интервалу этапа или прогрессивно.</p>
          <label className="block text-[13px] font-semibold">Прогрессивные интервалы, дни
            <input value={progressiveText} disabled={!canEdit}
              onChange={(event) => setProgressiveText(event.target.value)}
              className="mt-2 w-full rounded-lg border border-line bg-subtle px-3 py-2 text-[13px] font-normal" />
          </label>
          <p className="text-[12px] text-muted">
            Каждый интервал отсчитывается от предыдущего успешно отправленного касания,
            а не от создания лида. Ошибка отправки и черновик не продвигают цепочку.
            Любой ответ клиента отменяет цепочку. После последнего интервала без ответа
            лид удаляется сразу — ожидания и архива нет.
          </p>
        </section>

        <label className="flex items-center gap-2 text-[13px] font-semibold text-fg">
          <input
            type="checkbox"
            checked={settings.drafts_only}
            disabled={!canEdit}
            onChange={(event) => setSettings((s) => ({ ...s, drafts_only: event.target.checked }))}
          />
          Только черновики — ИИ ничего не отправляет сам
        </label>
        {settings.drafts_only && (
          <p className="pl-6 text-[12px] text-muted">
            Каждое сообщение ИИ будет ждать подтверждения в «Журнал событий» → «Черновики
            автопилота», пока вы не нажмёте «Отправить».
          </p>
        )}
      </div>

      {error && (
        <p className="mt-3 rounded-lg border border-danger-border bg-danger-soft p-2.5 text-[12px] text-danger">
          {error}
        </p>
      )}
      {saved && !error && <p className="mt-3 text-[12px] text-accent">Сохранено.</p>}

      {canEdit && (
        <button
          type="button"
          onClick={() => void save()}
          disabled={busy}
          className="mt-4 inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60"
        >
          {busy ? <Loader2 className="animate-spin" size={16} /> : <Save size={16} />}
          Сохранить
        </button>
      )}
    </Panel>
  );
}

export function GeneralSettings() {
  const router = useRouter();
  const [organization, setOrganization] = useState<Organization | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    Promise.all([api<Organization>("/organizations/current"), api<Me>("/auth/me")])
      .then(([nextOrganization, nextMe]) => {
        setOrganization(nextOrganization);
        setMe(nextMe);
      })
      .catch((reason: unknown) =>
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить настройки."),
      )
      .finally(() => setLoaded(true));
  }, []);

  if (!loaded) {
    return (
      <Panel className="flex min-h-40 items-center justify-center gap-2 text-[13px] text-muted">
        <Loader2 className="animate-spin" size={18} />
        Загружаем настройки…
      </Panel>
    );
  }

  if (error) {
    return (
      <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
        {error}
      </p>
    );
  }

  const canEditOrg = me?.permissions.includes("*") || me?.permissions.includes("organization.update");
  const canEditCompany = Boolean(canEditOrg && me?.roles.includes("OWNER"));

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {organization && (
        <OrganizationPanel initial={organization} canEdit={canEditCompany} onSaved={setOrganization} />
      )}

      <Panel className="flex flex-col justify-between p-5">
        <div>
          <h2 className="text-[15px] font-bold text-heading">Ваш доступ</h2>
          <p className="mt-1 text-[12px] text-muted">
            AI действует строго в этих правах и запрашивает подтверждение перед рискованным
            действием.
          </p>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {me?.roles.map((role) => (
              <span
                key={role}
                className="rounded-full border border-accent-border bg-accent-soft px-2.5 py-1 text-[11px] font-semibold text-accent"
              >
                {role}
              </span>
            ))}
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {me?.permissions.map((permission) => (
              <span
                key={permission}
                className="rounded-full bg-subtle px-2.5 py-1 text-[11px] text-muted"
              >
                {/* Owners carry the wildcard grant; "*" on its own reads as a glitch. */}
                {permission === "*" ? "все права" : permission}
              </span>
            ))}
          </div>
        </div>

        <div className="mt-6 border-t border-line pt-4">
          <button
            type="button"
            onClick={() => logout(router)}
            className="inline-flex items-center gap-2 rounded-lg border border-danger-border bg-danger-soft px-3 py-2 text-[12px] font-semibold text-danger transition-colors hover:bg-danger hover:text-white"
          >
            <LogOut size={15} />
            Выйти из кабинета
          </button>
        </div>
      </Panel>

      {organization && organization.workspace_profile !== "ALFA" && (
        <div className="lg:col-span-2">
          <AutopilotPanel initial={organization.autopilot} canEdit={Boolean(canEditOrg)} />
        </div>
      )}
    </div>
  );
}
