"use client";

import { Check, Loader2, Pause, PhoneCall, Play, Save, ShieldCheck, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api, apiUrl, getToken } from "@/lib/api";
import type { OrganizationSummary, TelephonySettings as Settings } from "@/lib/contracts";

const FIELD =
  "mt-1 w-full rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none focus:border-line-strong disabled:opacity-60";

const VOICES: Array<{ value: Settings["voice"]; label: string; hint: string }> = [
  { value: "ash", label: "Ash", hint: "Мужской вариант" },
  { value: "echo", label: "Echo", hint: "Мужской вариант" },
  { value: "onyx", label: "Onyx", hint: "Низкий мужской вариант" },
  { value: "alloy", label: "Alloy", hint: "Нейтральный" },
  { value: "ballad", label: "Ballad", hint: "Выразительный" },
  { value: "coral", label: "Coral", hint: "Мягкий" },
  { value: "fable", label: "Fable", hint: "Выразительный" },
  { value: "nova", label: "Nova", hint: "Энергичный" },
  { value: "sage", label: "Sage", hint: "Спокойный" },
  { value: "shimmer", label: "Shimmer", hint: "Лёгкий" },
  { value: "verse", label: "Verse", hint: "Нейтральный" },
  { value: "marin", label: "Marin", hint: "По умолчанию" },
  { value: "cedar", label: "Cedar", hint: "Спокойный" },
];

export function TelephonySettings() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [canEdit, setCanEdit] = useState(false);
  const [hoursEnabled, setHoursEnabled] = useState(true);
  const [from, setFrom] = useState(9);
  const [to, setTo] = useState(20);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [previewing, setPreviewing] = useState<Settings["voice"] | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const previewUrlRef = useRef<string | null>(null);

  useEffect(() => {
    Promise.all([
      api<OrganizationSummary>("/organizations/current"),
      api<{ permissions: string[] }>("/auth/me"),
    ])
      .then(([organization, me]) => {
        const value = organization.telephony;
        if (!value) throw new Error("Настройки телефонии недоступны.");
        setSettings(value);
        setHoursEnabled(value.active_hours !== null);
        setFrom(value.active_hours?.[0] ?? 9);
        setTo(value.active_hours?.[1] ?? 20);
        setCanEdit(me.permissions.includes("*") || me.permissions.includes("organization.update"));
      })
      .catch((reason: unknown) =>
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить настройки."),
      );
  }, []);

  useEffect(() => () => {
    audioRef.current?.pause();
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
  }, []);

  async function previewVoice(voice: Settings["voice"]) {
    if (previewing === voice) {
      audioRef.current?.pause();
      setPreviewing(null);
      return;
    }
    setError("");
    audioRef.current?.pause();
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    setPreviewing(voice);
    try {
      const response = await fetch(apiUrl(`/organizations/current/telephony/voice-preview?voice=${voice}`), {
        headers: { Authorization: `Bearer ${getToken() ?? ""}` },
      });
      if (!response.ok) throw new Error("Не удалось загрузить голос.");
      previewUrlRef.current = URL.createObjectURL(await response.blob());
      const audio = new Audio(previewUrlRef.current);
      audioRef.current = audio;
      audio.onended = () => setPreviewing(null);
      await audio.play();
    } catch (reason) {
      setPreviewing(null);
      setError(reason instanceof Error ? reason.message : "Не удалось воспроизвести голос.");
    }
  }

  async function save() {
    if (!settings || busy) return;
    setBusy(true);
    setSaved(false);
    setError("");
    try {
      const payload: Settings = {
        ...settings,
        active_hours: hoursEnabled ? [from, to] : null,
      };
      const result = await api<Settings>("/organizations/current/telephony", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      setSettings(result);
      setSaved(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить телефонию.");
    } finally {
      setBusy(false);
    }
  }

  if (!settings && !error) {
    return <Panel className="flex min-h-48 items-center justify-center gap-2 text-muted"><Loader2 className="animate-spin" size={18} />Загружаем телефонию…</Panel>;
  }
  if (!settings) return <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-danger">{error}</p>;

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Panel className="p-5">
        <div className="flex items-start gap-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent"><PhoneCall size={19} /></span>
          <div><h2 className="text-[15px] font-bold text-heading">Основные настройки звонков</h2><p className="mt-1 text-[12px] text-muted">Политика голосового канала. Данные подключения и секреты SIP будут настраиваться отдельно.</p></div>
        </div>

        <div className="mt-5 space-y-4">
          <label className="flex items-center gap-2 text-[13px] font-semibold"><input type="checkbox" checked={settings.enabled} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, enabled: event.target.checked, ai_enabled: event.target.checked ? settings.ai_enabled : false })} />Телефония включена</label>
          <label className="flex items-center gap-2 text-[13px] font-semibold"><input type="checkbox" checked={settings.ai_enabled} disabled={!canEdit || !settings.enabled} onChange={(event) => setSettings({ ...settings, ai_enabled: event.target.checked })} />AI может вести голосовой разговор</label>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-[12px] text-muted">Провайдер<select value={settings.provider} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, provider: event.target.value as Settings["provider"] })} className={FIELD}><option value="SIP">SIP</option><option value="TWILIO">Twilio</option><option value="ZADARMA">Zadarma</option><option value="ASTERISK">Asterisk</option><option value="CUSTOM">Другой</option></select></label>
            <label className="text-[12px] text-muted">Название подключения<input value={settings.connection_name} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, connection_name: event.target.value })} placeholder="Основная телефония" className={FIELD} /></label>
            <label className="text-[12px] text-muted">Исходящий номер<input value={settings.outbound_number} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, outbound_number: event.target.value })} placeholder="+7 701 000 00 00" className={FIELD} /></label>
            <label className="text-[12px] text-muted">Перевод на менеджера<input value={settings.transfer_number} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, transfer_number: event.target.value })} placeholder="Внутренний или мобильный номер" className={FIELD} /></label>
            <label className="text-[12px] text-muted">Попыток на лида в день<input type="number" min={1} max={10} value={settings.max_attempts_per_lead_per_day} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, max_attempts_per_lead_per_day: Number(event.target.value) })} className={FIELD} /></label>
            <label className="text-[12px] text-muted">Максимальная длительность, мин.<input type="number" min={1} max={60} value={settings.max_call_duration_minutes} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, max_call_duration_minutes: Number(event.target.value) })} className={FIELD} /></label>
          </div>

          <div className="rounded-xl border border-line p-4">
            <div className="flex items-start gap-2"><Volume2 size={18} className="mt-0.5 text-accent" /><div><h3 className="text-[13px] font-bold text-heading">Голос AI-менеджера</h3><p className="mt-1 text-[12px] text-muted">Выберите голос для тестов и будущих AI-звонков. Ash, Echo и Onyx — варианты с мужским звучанием.</p></div></div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {VOICES.map((voice) => <div
                key={voice.value}
                role="radio"
                aria-checked={settings.voice === voice.value}
                tabIndex={canEdit ? 0 : -1}
                onClick={() => canEdit && setSettings({ ...settings, voice: voice.value })}
                onKeyDown={(event) => {
                  if (canEdit && (event.key === "Enter" || event.key === " ")) {
                    event.preventDefault();
                    setSettings({ ...settings, voice: voice.value });
                  }
                }}
                className={`flex cursor-pointer items-center gap-2 rounded-xl border p-2 transition-colors ${settings.voice === voice.value ? "border-accent-border bg-accent-soft" : "border-line hover:border-line-strong"} ${canEdit ? "" : "cursor-default"}`}
              >
                <button type="button" aria-label={`Прослушать ${voice.label}`} title={`Прослушать ${voice.label}`} onClick={(event) => { event.stopPropagation(); void previewVoice(voice.value); }} className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-line bg-panel text-muted hover:text-heading">
                  {previewing === voice.value ? <Pause size={14} /> : <Play size={14} fill="currentColor" />}
                </button>
                <div className="min-w-0 flex-1"><b className="block text-[12px] text-heading">{voice.label}</b><span className="block truncate text-[10px] text-muted">{voice.hint}</span></div>
                {settings.voice === voice.value && <Check size={15} className="shrink-0 text-accent" aria-label="Выбрано" />}
              </div>)}
            </div>
            <p className="mt-3 text-[11px] text-faint">Нажмите ▶, чтобы прослушать. Выбранный голос сохранится после нажатия «Сохранить настройки».</p>
          </div>

          <div className="rounded-xl border border-line p-4">
            <label className="flex items-center gap-2 text-[13px] font-semibold"><input type="checkbox" checked={hoursEnabled} disabled={!canEdit} onChange={(event) => setHoursEnabled(event.target.checked)} />Звонить только в заданные часы</label>
            {hoursEnabled && <div className="mt-3 flex items-center gap-2 text-[12px] text-muted">с <input type="number" min={0} max={23} value={from} disabled={!canEdit} onChange={(event) => setFrom(Number(event.target.value))} className="w-16 rounded-lg border border-line bg-subtle px-2 py-1 text-fg" /> до <input type="number" min={0} max={23} value={to} disabled={!canEdit} onChange={(event) => setTo(Number(event.target.value))} className="w-16 rounded-lg border border-line bg-subtle px-2 py-1 text-fg" /> по часовому поясу организации</div>}
          </div>

          <div className="space-y-3 rounded-xl border border-line p-4">
            <label className="flex items-center gap-2 text-[13px] font-semibold"><input type="checkbox" checked={settings.announce_ai} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, announce_ai: event.target.checked })} />Сообщать, что звонит AI</label>
            <label className="flex items-center gap-2 text-[13px] font-semibold"><input type="checkbox" checked={settings.record_calls} disabled={!canEdit} onChange={(event) => setSettings({ ...settings, record_calls: event.target.checked })} />Записывать разговоры</label>
            <label className="block text-[12px] text-muted">Предупреждение о записи<textarea rows={2} value={settings.recording_notice} disabled={!canEdit || !settings.record_calls} onChange={(event) => setSettings({ ...settings, recording_notice: event.target.value })} className={FIELD} /></label>
          </div>
        </div>

        {error && <p className="mt-3 text-[12px] text-danger">{error}</p>}
        {saved && !error && <p className="mt-3 text-[12px] text-accent">Настройки сохранены.</p>}
        {canEdit && <button type="button" onClick={() => void save()} disabled={busy} className="mt-4 inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg disabled:opacity-60">{busy ? <Loader2 className="animate-spin" size={15} /> : <Save size={15} />}Сохранить настройки</button>}
      </Panel>

      <Panel className="h-fit p-5">
        <ShieldCheck size={21} className="text-accent" />
        <h3 className="mt-3 text-[14px] font-bold text-heading">Подключение ещё не выполнено</h3>
        <p className="mt-2 text-[12px] leading-relaxed text-muted">Эти параметры готовят правила работы. Для реальных вызовов потребуется SIP-аккаунт или провайдер телефонии и отдельное безопасное подключение ключей.</p>
      </Panel>
    </div>
  );
}
