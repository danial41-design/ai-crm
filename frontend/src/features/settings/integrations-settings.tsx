"use client";

import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Database,
  Download,
  Instagram,
  Loader2,
  MessageSquare,
  QrCode,
  RefreshCw,
  Smartphone,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api, apiOrigin } from "@/lib/api";
import type {
  AlfaCRMImportJob,
  Integration,
  InstagramConnected,
  WahaConnected,
  WahaQrResponse,
  WahaQrSessionStatus,
} from "@/lib/contracts";

const STATUS_LABEL: Record<string, string> = {
  CONNECTED: "Подключено",
  DISCONNECTED: "Не подключено",
  ERROR: "Ошибка подключения",
};

const STATUS_TONE: Record<string, string> = {
  CONNECTED: "border-accent-border bg-accent-soft text-accent",
  DISCONNECTED: "border-warn-border bg-warn-soft text-warn",
  ERROR: "border-danger-border bg-danger-soft text-danger",
};

const FIELD =
  "w-full rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none placeholder:text-muted focus:border-line-strong";

function QrModal({
  onClose,
  onConnected,
  force = false,
}: {
  onClose: () => void;
  onConnected: () => void;
  force?: boolean;
}) {
  const [loading, setLoading] = useState(true);
  const [qrImage, setQrImage] = useState<string | null>(null);
  const [statusText, setStatusText] = useState("Инициализация WhatsApp сессии…");
  const [isSuccess, setIsSuccess] = useState(false);
  const [connectedPhone, setConnectedPhone] = useState<string | null>(null);
  const [error, setError] = useState("");
  const timerRef = useRef<NodeJS.Timeout | null>(null);

  const fetchQr = useCallback(async () => {
    try {
      const res = await api<WahaQrResponse>("/integrations/waha/session/qr");
      if (res.qr_image) {
        setQrImage(res.qr_image);
        setStatusText("Наведите камеру на QR-код");
        setError("");
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "QR-код пока не готов.");
    }
  }, []);

  const initSession = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      await api(`/integrations/waha/session/start${force ? "?force=true" : ""}`, {
        method: "POST",
      });
      await fetchQr();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Не удалось запустить сессию WAHA. Проверьте статус контейнера.",
      );
    } finally {
      setLoading(false);
    }
  }, [force, fetchQr]);

  const refreshQr = useCallback(async () => {
    setLoading(true);
    setQrImage(null);
    setError("");
    setStatusText("Создаём новый QR-код…");
    try {
      await api("/integrations/waha/session/start?force=true", { method: "POST" });
      await fetchQr();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось обновить QR-код.");
    } finally {
      setLoading(false);
    }
  }, [fetchQr]);

  useEffect(() => {
    const initTimer = setTimeout(() => void initSession(), 0);

    // Start polling status
    timerRef.current = setInterval(async () => {
      try {
        const res = await api<WahaQrSessionStatus>("/integrations/waha/session/status");
        if (res.ok || res.status === "WORKING") {
          setIsSuccess(true);
          setConnectedPhone(res.phone ?? null);
          setStatusText("WhatsApp успешно подключен!");
          if (timerRef.current) clearInterval(timerRef.current);
          setTimeout(() => {
            onConnected();
            onClose();
          }, 1500);
        } else if (res.status === "SCAN_QR_CODE") {
          setQrImage((prev) => {
            if (!prev) void fetchQr();
            return prev;
          });
        } else if (res.status === "FAILED") {
          setQrImage(null);
          setStatusText("Срок действия QR-кода истёк");
          setError("Нажмите «Создать новый QR», чтобы перезапустить подключение.");
        }
      } catch {
        // ignore polling errors
      }
    }, 2500);

    return () => {
      clearTimeout(initTimer);
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [initSession, fetchQr, onConnected, onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm">
      <div className="relative w-full max-w-md rounded-2xl border border-line bg-panel p-6 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          className="absolute right-4 top-4 rounded-lg p-1.5 text-muted hover:bg-subtle hover:text-fg"
        >
          <X size={18} />
        </button>

        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-soft text-accent">
            <QrCode size={22} />
          </div>
          <div>
            <h3 className="text-[16px] font-bold text-heading">Подключение WhatsApp</h3>
            <p className="text-[12px] text-muted">Сканирование QR-кода через телефон</p>
          </div>
        </div>

        {error && (
          <div className="mt-4 rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">
            {error}
          </div>
        )}

        <div className="mt-6 flex flex-col items-center justify-center">
          {isSuccess ? (
            <div className="flex flex-col items-center py-8 text-center">
              <CheckCircle2 size={56} className="text-accent animate-bounce" />
              <b className="mt-4 text-[16px] text-heading">Успешно подключено!</b>
              {connectedPhone && (
                <p className="mt-1 text-[13px] text-muted">Номер: +{connectedPhone}</p>
              )}
            </div>
          ) : (
            <div className="relative flex h-60 w-60 items-center justify-center rounded-2xl border-2 border-dashed border-line bg-subtle p-2">
              {loading || !qrImage ? (
                <div className="flex flex-col items-center gap-2 text-center text-[12px] text-muted">
                  <Loader2 className="animate-spin text-accent" size={28} />
                  <span>Генерация QR-кода…</span>
                </div>
              ) : (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={qrImage}
                  alt="WhatsApp QR Code"
                  className="h-full w-full rounded-xl object-contain"
                />
              )}
            </div>
          )}

          <p className="mt-4 text-center text-[13px] font-medium text-heading">
            {statusText}
          </p>
        </div>

        {!isSuccess && (
          <div className="mt-5 rounded-xl bg-subtle p-4">
            <b className="text-[12px] font-semibold text-heading">Как подключить:</b>
            <ol className="mt-2 space-y-1.5 text-[12px] text-muted">
              <li className="flex items-start gap-2">
                <span className="font-bold text-accent">1.</span>
                <span>Откройте <b>WhatsApp</b> на телефоне.</span>
              </li>
              <li className="flex items-start gap-2">
                <span className="font-bold text-accent">2.</span>
                <span>
                  Нажмите <b>Настройки</b> (или три точки) → <b>Связанные устройства</b>.
                </span>
              </li>
              <li className="flex items-start gap-2">
                <span className="font-bold text-accent">3.</span>
                <span>Нажмите <b>Привязать устройство</b> и наведите камеру на QR-код.</span>
              </li>
            </ol>
          </div>
        )}

        <div className="mt-6 flex justify-between gap-3">
          <button
            type="button"
            onClick={() => void refreshQr()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-[12px] font-medium text-muted hover:bg-subtle hover:text-fg"
          >
            <RefreshCw size={14} />
            Создать новый QR
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-line px-4 py-2 text-[12px] font-semibold text-fg hover:bg-subtle"
          >
            Закрыть
          </button>
        </div>
      </div>
    </div>
  );
}

function ManualConnectForm({
  onConnected,
}: {
  onConnected: (result: WahaConnected) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      onConnected(
        await api<WahaConnected>("/integrations/waha", {
          method: "POST",
          body: JSON.stringify({
            base_url: String(form.get("base_url") ?? "").trim(),
            session: String(form.get("session") ?? "default").trim() || "default",
            credential_ref: String(form.get("credential_ref") ?? "").trim(),
          }),
        }),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Канал не подключился.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel className="p-5">
      <h3 className="text-[14px] font-bold text-heading">Ручное подключение WAHA</h3>
      <p className="mt-1 text-[12px] leading-relaxed text-muted">
        Для подключения внешнего сервера WAHA укажите адрес и имя переменной окружения с API-ключом.
      </p>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <label className="block">
          <span className="mb-1.5 block text-[12px] font-semibold text-muted">Адрес WAHA</span>
          <input
            name="base_url"
            required
            defaultValue="http://waha:3000"
            placeholder="http://waha:3000"
            className={FIELD}
          />
        </label>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">Сессия</span>
            <input name="session" defaultValue="default" className={FIELD} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">
              Переменная с ключом
            </span>
            <input
              name="credential_ref"
              required
              defaultValue="env:WAHA_API_KEY"
              pattern="env:[A-Z][A-Z0-9_]{2,63}"
              title="Например: env:WAHA_API_KEY"
              className={FIELD}
            />
          </label>
        </div>
        {error && (
          <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60"
        >
          {busy && <Loader2 className="animate-spin" size={16} />}
          Сохранить подключение
        </button>
      </form>
    </Panel>
  );
}

function WebhookCard({ result }: { result: WahaConnected }) {
  return (
    <Panel className="border-warn-border bg-warn-soft p-5">
      <div className="flex gap-3">
        <AlertTriangle size={18} className="mt-0.5 shrink-0 text-warn" />
        <div className="min-w-0">
          <b className="text-[14px] text-heading">Токен вебхука</b>
          <p className="mt-1 text-[12px] leading-relaxed text-muted">
            Адрес для вебхуков входящих сообщений WhatsApp:
          </p>
          <dl className="mt-3 space-y-2 text-[12px]">
            <div>
              <dt className="font-semibold text-muted">URL</dt>
              <dd className="mt-0.5 break-all rounded-lg border border-line bg-panel px-2.5 py-1.5 font-mono text-fg">
                {apiOrigin()}
                {result.webhook_path}
              </dd>
            </div>
          </dl>
        </div>
      </div>
    </Panel>
  );
}

function InstagramSetup({
  integration,
  result,
  busy,
  onConnected,
  onCheck,
  onDisconnect,
}: {
  integration?: Integration;
  result: InstagramConnected | null;
  busy: boolean;
  onConnected: (result: InstagramConnected) => void;
  onCheck: () => void;
  onDisconnect: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaving(true);
    setError("");
    try {
      const connected = await api<InstagramConnected>("/integrations/instagram", {
        method: "POST",
        body: JSON.stringify({
          account_id: String(form.get("account_id") ?? "").trim(),
          api_version: String(form.get("api_version") ?? "v25.0").trim(),
          credential_ref: String(form.get("credential_ref") ?? "").trim(),
          app_secret_ref: String(form.get("app_secret_ref") ?? "").trim(),
        }),
      });
      onConnected(connected);
      setOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Instagram не подключился.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-[#833AB4]/15 via-[#E1306C]/15 to-[#FCAF45]/20 text-[#E1306C]">
            <Instagram size={25} />
          </div>
          <div>
            <div className="flex items-center gap-2.5">
              <b className="text-[16px] font-bold text-heading">Instagram Direct</b>
              <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${integration ? STATUS_TONE[integration.status] : STATUS_TONE.DISCONNECTED}`}>
                {integration ? STATUS_LABEL[integration.status] : "Не подключено"}
              </span>
            </div>
            <p className="mt-1 max-w-2xl text-[13px] leading-relaxed text-muted">
              ИИ отвечает на входящие сообщения действующих клиентов. Первым писать в Instagram канал не будет.
            </p>
            {integration?.config.username && (
              <p className="mt-2 text-[12px] font-medium text-heading">@{integration.config.username}</p>
            )}
            {integration?.last_error && <p className="mt-2 text-[12px] text-danger">{integration.last_error}</p>}
          </div>
        </div>
        <div className="flex gap-2">
          {integration && (
            <>
              <button type="button" disabled={busy} onClick={onCheck} className="inline-flex items-center gap-2 rounded-xl border border-line px-3.5 py-2 text-[12px] font-semibold hover:bg-subtle disabled:opacity-50">
                {busy ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} Проверить
              </button>
              <button type="button" disabled={busy} onClick={onDisconnect} className="inline-flex items-center gap-2 rounded-xl border border-danger-border px-3.5 py-2 text-[12px] font-semibold text-danger hover:bg-danger-soft disabled:opacity-50"><Trash2 size={14} /> Отключить</button>
            </>
          )}
          <button type="button" onClick={() => setOpen((value) => !value)} className="rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg hover:bg-solid-hover">
            {integration ? "Переподключить" : "Подключить"}
          </button>
        </div>
      </div>

      {result && (
        <div className="mt-5 rounded-xl border border-warn-border bg-warn-soft p-4 text-[12px]">
          <b className="text-heading">Добавьте вебхук в Meta App Dashboard</b>
          <p className="mt-1 text-muted">Эти данные показываются один раз. Подпишитесь на событие <code>messages</code>.</p>
          <div className="mt-3 space-y-2">
            <div><span className="font-semibold text-muted">Callback URL</span><div className="mt-1 break-all rounded-lg border border-line bg-panel px-2.5 py-1.5 font-mono">{apiOrigin()}{result.webhook_path}</div></div>
            <div><span className="font-semibold text-muted">Verify token</span><div className="mt-1 break-all rounded-lg border border-line bg-panel px-2.5 py-1.5 font-mono">{result.verify_token}</div></div>
          </div>
        </div>
      )}

      {open && (
        <form onSubmit={submit} className="mt-5 grid gap-3 border-t border-line pt-5 md:grid-cols-2">
          <label className="text-[12px] text-muted">ID профессионального Instagram-аккаунта<input required name="account_id" inputMode="numeric" defaultValue={integration?.config.account_id} className={`${FIELD} mt-1`} /></label>
          <label className="text-[12px] text-muted">Версия Graph API<input required name="api_version" defaultValue={integration?.config.api_version ?? "v25.0"} className={`${FIELD} mt-1`} /></label>
          <label className="text-[12px] text-muted">Переменная с Access Token<input required name="credential_ref" defaultValue={integration?.credential_ref ?? "env:INSTAGRAM_ACCESS_TOKEN"} pattern="env:[A-Z][A-Z0-9_]{2,63}" className={`${FIELD} mt-1`} /></label>
          <label className="text-[12px] text-muted">Переменная с App Secret<input required name="app_secret_ref" defaultValue="env:META_APP_SECRET" pattern="env:[A-Z][A-Z0-9_]{2,63}" className={`${FIELD} mt-1`} /></label>
          {error && <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger md:col-span-2">{error}</p>}
          <div className="md:col-span-2"><button disabled={saving} type="submit" className="inline-flex items-center gap-2 rounded-xl bg-solid px-5 py-2.5 text-[13px] font-bold text-solid-fg disabled:opacity-50">{saving && <Loader2 size={15} className="animate-spin" />} Проверить и подключить</button></div>
        </form>
      )}
    </Panel>
  );
}

function AlfaCRMImportCard({ onImported }: { onImported: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [hostname, setHostname] = useState("");
  const [email, setEmail] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [branches, setBranches] = useState("");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<AlfaCRMImportJob | null>(null);

  const loadJob = useCallback(async () => {
    try {
      const latest = await api<AlfaCRMImportJob | null>("/integrations/alfacrm/import/latest");
      setJob(latest);
      return latest;
    } catch {
      // The settings page itself handles connection failures. A short polling
      // failure must not erase the last known import progress from the screen.
      return null;
    }
  }, []);

  useEffect(() => {
    void loadJob();
  }, [loadJob]);

  const isActive = job?.status === "QUEUED" || job?.status === "RUNNING";

  useEffect(() => {
    if (isActive) setOpen(true);
  }, [isActive]);

  useEffect(() => {
    if (!isActive) return;
    const timer = window.setInterval(() => void loadJob(), 2_000);
    return () => window.clearInterval(timer);
  }, [isActive, loadJob]);

  useEffect(() => {
    if (job?.status === "COMPLETED" || job?.status === "COMPLETED_WITH_WARNINGS") {
      void onImported();
    }
  }, [job?.status, onImported]);

  async function runImport() {
    setStarting(true);
    setError("");
    try {
      const started = await api<AlfaCRMImportJob>("/integrations/alfacrm/import", {
        method: "POST",
        body: JSON.stringify({
          hostname,
          email,
          api_key: apiKey,
          branch_ids: branches
            .split(",")
            .map((value) => value.trim())
            .filter(Boolean)
            .map(Number)
            .filter(Number.isInteger),
        }),
      });
      setJob(started);
      setApiKey("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Импорт из АльфаCRM не удался.");
    } finally {
      setStarting(false);
    }
  }

  return (
    <Panel className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-info-soft text-accent"><Database size={25} /></div>
          <div>
            <b className="text-[16px] font-bold text-heading">Импорт из АльфаCRM</b>
            <p className="mt-1 max-w-2xl text-[13px] leading-relaxed text-muted">Переносит филиалы, клиентов, педагогов, группы, предметы, аудитории, уроки, расписание, платежи и коммуникации. Повторный импорт обновляет записи по ID.</p>
            <p className="mt-1 text-[11px] text-faint">Импорт продолжается в фоне, даже если перейти в другой раздел или выйти из аккаунта. API-ключ не сохраняется в CRM.</p>
          </div>
        </div>
        <button type="button" onClick={() => setOpen((value) => !value)} className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2.5 text-[12px] font-bold hover:bg-subtle"><Download size={16} />{open ? "Скрыть" : "Начать импорт"}</button>
      </div>
      {open && (
        <div className="mt-5 border-t border-line pt-5">
          {error && <p className="mb-3 rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">{error}</p>}
          <div className="grid gap-3 md:grid-cols-2">
            <label className="text-[12px] text-muted">Hostname кабинета<input className={`${FIELD} mt-1`} value={hostname} onChange={(e) => setHostname(e.target.value)} placeholder="school.s20.online" /></label>
            <label className="text-[12px] text-muted">E-mail API-пользователя<input type="email" className={`${FIELD} mt-1`} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="api@school.kz" /></label>
            <label className="text-[12px] text-muted">API-ключ v2api<input type="password" autoComplete="off" className={`${FIELD} mt-1`} value={apiKey} onChange={(e) => setApiKey(e.target.value)} /></label>
            <label className="text-[12px] text-muted">ID филиалов, необязательно<input className={`${FIELD} mt-1`} value={branches} onChange={(e) => setBranches(e.target.value)} placeholder="1, 2 — пусто означает все" /></label>
          </div>
          <div className="mt-4 flex items-center gap-3">
            <button type="button" disabled={starting || isActive || !hostname || !email || !apiKey} onClick={() => void runImport()} className="inline-flex items-center gap-2 rounded-xl bg-solid px-5 py-2.5 text-[13px] font-bold text-solid-fg hover:bg-solid-hover disabled:opacity-50">{starting ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}{starting ? "Ставим в очередь…" : isActive ? "Импорт уже выполняется" : "Импортировать данные"}</button>
            {isActive && <span className="text-[11px] text-muted">Можно закрыть эту страницу — импорт не остановится.</span>}
          </div>
          {job && isActive && (
            <div className="mt-4 rounded-xl border border-info-border bg-info-soft p-4 text-[12px]">
              <div className="flex items-center justify-between gap-3 text-heading"><b>Импорт выполняется</b><span className="font-bold">{job.progress_percent}%</span></div>
              <div className="mt-2 h-2 overflow-hidden rounded-full bg-panel"><div className="h-full rounded-full bg-solid transition-all duration-500" style={{ width: `${job.progress_percent}%` }} /></div>
              <p className="mt-2 text-muted">{job.current_section || "Подготовка"}{job.progress_total > 0 ? ` · ${job.progress_current} из ${job.progress_total} разделов` : ""}</p>
            </div>
          )}
          {job && !isActive && (
            <div className={`mt-4 rounded-xl border p-4 text-[12px] ${job.status === "FAILED" ? "border-danger-border bg-danger-soft" : "border-accent-border bg-accent-soft"}`}>
              <b className="text-heading">{job.status === "FAILED" ? "Импорт не завершён" : job.status === "COMPLETED_WITH_WARNINGS" ? "Импорт завершён с предупреждениями" : "Импорт завершён"}</b>
              <p className="mt-1 text-muted">Филиалов: {job.branches.length}. {Object.entries(job.counts).map(([key, value]) => `${key}: ${value}`).join(" · ") || "Записей не найдено"}</p>
              {job.errors.length > 0 && <details className="mt-2 text-warn"><summary>Сообщения импорта: {job.errors.length}</summary><ul className="mt-1 list-disc pl-5">{job.errors.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></details>}
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

export function IntegrationsSettings() {
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [connected, setConnected] = useState<WahaConnected | null>(null);
  const [instagramConnected, setInstagramConnected] = useState<InstagramConnected | null>(null);
  const [showQrModal, setShowQrModal] = useState(false);
  const [forceRestart, setForceRestart] = useState(false);
  const [showManual, setShowManual] = useState(false);
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setIntegrations(await api<Integration[]>("/integrations"));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить интеграции.");
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      await load();
    })();
  }, [load]);

  async function check(integration: Integration) {
    setBusyId(integration.id);
    setError("");
    try {
      const updated = await api<Integration>(`/integrations/${integration.id}/check`, {
        method: "POST",
      });
      setIntegrations((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Проверка не удалась.");
    } finally {
      setBusyId("");
    }
  }

  async function disconnect(integration: Integration) {
    const title = integration.provider === "instagram" ? "Instagram" : "WhatsApp";
    if (!confirm(`Вы уверены, что хотите отключить ${title}?`)) return;
    setBusyId(integration.id);
    setError("");
    try {
      await api(`/integrations/${integration.id}`, { method: "DELETE" });
      setIntegrations((current) => current.filter((item) => item.id !== integration.id));
      setConnected(null);
      if (integration.provider === "instagram") setInstagramConnected(null);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Отключить канал не удалось.");
    } finally {
      setBusyId("");
    }
  }

  if (!loaded) {
    return (
      <Panel className="flex min-h-40 items-center justify-center gap-2 text-[13px] text-muted">
        <Loader2 className="animate-spin" size={18} />
        Загружаем интеграции…
      </Panel>
    );
  }

  const wahaIntegration = integrations.find((i) => i.provider === "waha");
  const instagramIntegration = integrations.find((i) => i.provider === "instagram");

  return (
    <div className="space-y-6">
      {error && (
        <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
          {error}
        </p>
      )}

      {connected && <WebhookCard result={connected} />}

      <AlfaCRMImportCard onImported={load} />

      <InstagramSetup
        integration={instagramIntegration}
        result={instagramConnected}
        busy={busyId === instagramIntegration?.id}
        onConnected={(result) => {
          setInstagramConnected(result);
          void load();
        }}
        onCheck={() => instagramIntegration && void check(instagramIntegration)}
        onDisconnect={() => instagramIntegration && void disconnect(instagramIntegration)}
      />

      {/* Main WhatsApp Card */}
      <Panel className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-4">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#25D366]/10 text-[#25D366]">
              <MessageSquare size={26} />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <b className="text-[16px] font-bold text-heading">WhatsApp</b>
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                    wahaIntegration
                      ? STATUS_TONE[wahaIntegration.status] ?? "border-line bg-subtle text-muted"
                      : "border-warn-border bg-warn-soft text-warn"
                  }`}
                >
                  {wahaIntegration
                    ? STATUS_LABEL[wahaIntegration.status] ?? wahaIntegration.status
                    : "Не подключено"}
                </span>
              </div>
              <p className="mt-1 text-[13px] text-muted">
                Отправка и приём сообщений, AI-автоответчик и ведение переписки с клиентами.
              </p>
              {wahaIntegration?.config?.phone && (
                <div className="mt-2 flex items-center gap-2 text-[12px] font-medium text-heading">
                  <Smartphone size={14} className="text-muted" />
                  <span>Номер: +{wahaIntegration.config.phone}</span>
                  {wahaIntegration.config.push_name && (
                    <span className="text-muted">({wahaIntegration.config.push_name})</span>
                  )}
                </div>
              )}
              {wahaIntegration?.status === "ERROR" && wahaIntegration?.last_error && (
                <p className="mt-2 text-[12px] text-danger">{wahaIntegration.last_error}</p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {wahaIntegration?.status === "CONNECTED" ? (
              <>
                <button
                  type="button"
                  onClick={() => void check(wahaIntegration)}
                  disabled={busyId === wahaIntegration.id}
                  className="inline-flex items-center gap-2 rounded-xl border border-line px-3.5 py-2 text-[12px] font-semibold text-fg transition-colors hover:bg-subtle disabled:opacity-60"
                >
                  {busyId === wahaIntegration.id ? (
                    <Loader2 className="animate-spin" size={14} />
                  ) : (
                    <RefreshCw size={14} />
                  )}
                  Проверить
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setForceRestart(true);
                    setShowQrModal(true);
                  }}
                  className="inline-flex items-center gap-2 rounded-xl border border-line px-3.5 py-2 text-[12px] font-semibold text-fg transition-colors hover:bg-subtle"
                >
                  <QrCode size={14} />
                  Перепривязать
                </button>
                <button
                  type="button"
                  onClick={() => void disconnect(wahaIntegration)}
                  disabled={busyId === wahaIntegration.id}
                  className="inline-flex items-center gap-2 rounded-xl border border-danger-border px-3.5 py-2 text-[12px] font-semibold text-danger transition-colors hover:bg-danger-soft disabled:opacity-60"
                >
                  <Trash2 size={14} />
                  Отключить
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => {
                  setForceRestart(false);
                  setShowQrModal(true);
                }}
                className="inline-flex items-center gap-2 rounded-xl bg-[#25D366] px-5 py-2.5 text-[13px] font-bold text-white shadow-sm transition-opacity hover:opacity-95"
              >
                <QrCode size={18} />
                Подключить через QR-код
              </button>
            )}
          </div>
        </div>
      </Panel>

      {/* Manual Configuration Accordion */}
      <div>
        <button
          type="button"
          onClick={() => setShowManual((on) => !on)}
          className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-muted hover:text-fg"
        >
          {showManual ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          Расширенные настройки подключения (вручную)
        </button>

        {showManual && (
          <div className="mt-3">
            <ManualConnectForm
              onConnected={(result) => {
                setConnected(result);
                void load();
              }}
            />
          </div>
        )}
      </div>

      {showQrModal && (
        <QrModal
          force={forceRestart}
          onClose={() => {
            setShowQrModal(false);
            setForceRestart(false);
          }}
          onConnected={() => {
            setForceRestart(false);
            void load();
          }}
        />
      )}
    </div>
  );
}
