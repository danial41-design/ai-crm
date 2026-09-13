"use client";

import {
  Bot,
  ClipboardList,
  Clock3,
  FileText,
  History,
  Loader2,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Play,
  RefreshCw,
  Settings2,
  UserRound,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, FIELD } from "@/components/ui/controls";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { OrganizationSummary, TelephonySettings } from "@/lib/contracts";

type CallState = "idle" | "connecting" | "live" | "ended" | "error";

type TestSession = {
  test_call_id: string;
  client_secret: string;
  expires_at: number;
  model: string;
  pipeline_name: string;
  stage_name: string;
  knowledge_fragments: number;
};

type TestCallEvent = { id: string; kind: "lead_transcript" | "manager_transcript" | "technical_error"; text: string; created_at: string };
type TestCallLog = {
  id: string; status: string; model: string; pipeline_name: string; stage_name: string;
  lead_name: string | null; scenario: string | null; created_at: string; ended_at: string | null;
  failure_reason: string | null; event_count: number;
};
type TestCallLogDetail = TestCallLog & { prompt: string; events: TestCallEvent[] };

const CALL_LABEL: Record<CallState, string> = {
  idle: "Готов к тесту",
  connecting: "Соединяем…",
  live: "Разговор идёт",
  ended: "Тест завершён",
  error: "Не удалось подключиться",
};

function formatDuration(seconds: number) {
  const minutes = Math.floor(seconds / 60).toString().padStart(2, "0");
  const rest = (seconds % 60).toString().padStart(2, "0");
  return `${minutes}:${rest}`;
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" }).format(new Date(value));
}

function eventLabel(kind: TestCallEvent["kind"]) {
  if (kind === "lead_transcript") return "Вы (лид)";
  if (kind === "manager_transcript") return "ИИ-менеджер";
  return "Техническая ошибка";
}

export function CallsWorkspace() {
  const [settings, setSettings] = useState<TelephonySettings | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [callState, setCallState] = useState<CallState>("idle");
  const [callHint, setCallHint] = useState("ИИ начнёт разговор первым");
  const [error, setError] = useState("");
  const [muted, setMuted] = useState(false);
  const [duration, setDuration] = useState(0);
  const [leadName, setLeadName] = useState("");
  const [scenario, setScenario] = useState("");
  const [logs, setLogs] = useState<TestCallLog[]>([]);
  const [logsLoading, setLogsLoading] = useState(true);
  const [selectedLog, setSelectedLog] = useState<TestCallLogDetail | null>(null);
  const [logError, setLogError] = useState("");
  const [activeContext, setActiveContext] = useState<Pick<TestSession, "pipeline_name" | "stage_name" | "knowledge_fragments"> | null>(null);
  const peerRef = useRef<RTCPeerConnection | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const remoteAudioRef = useRef<HTMLAudioElement | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const activeTestCallIdRef = useRef<string | null>(null);

  useEffect(() => {
    api<OrganizationSummary>("/organizations/current")
      .then((organization) => setSettings(organization.telephony ?? null))
      .catch(() => setSettings(null))
      .finally(() => setLoaded(true));
  }, []);

  const refreshLogs = useCallback(async () => {
    setLogsLoading(true);
    try {
      setLogs(await api<TestCallLog[]>("/calls/test-sessions"));
      setLogError("");
    } catch (reason) {
      setLogError(reason instanceof Error ? reason.message : "Не удалось загрузить журнал");
    } finally {
      setLogsLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => { void refreshLogs(); }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshLogs]);

  const saveCallEvent = useCallback((kind: TestCallEvent["kind"], text: string) => {
    const callId = activeTestCallIdRef.current;
    const clean = text.trim();
    if (!callId || !clean) return;
    void api(`/calls/test-sessions/${callId}/events`, {
      method: "POST",
      body: JSON.stringify({ kind, text: clean }),
    }).catch(() => undefined);
  }, []);

  const finishCallLog = useCallback((status: "COMPLETED" | "FAILED", failureReason = "") => {
    const callId = activeTestCallIdRef.current;
    activeTestCallIdRef.current = null;
    if (!callId) return;
    void api(`/calls/test-sessions/${callId}/finish`, {
      method: "POST",
      body: JSON.stringify({ status, failure_reason: failureReason }),
    }).then(() => refreshLogs()).catch(() => undefined);
  }, [refreshLogs]);

  const stopCall = useCallback((nextState: CallState = "ended") => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
    peerRef.current?.close();
    peerRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (remoteAudioRef.current) remoteAudioRef.current.srcObject = null;
    setMuted(false);
    setCallState(nextState);
    finishCallLog(nextState === "error" ? "FAILED" : "COMPLETED", nextState === "error" ? "Соединение с голосовым ИИ прервано" : "");
    if (nextState === "ended") setCallHint("Можно запустить ещё один тест");
  }, [finishCallLog]);

  useEffect(() => () => stopCall("idle"), [stopCall]);

  const startCall = async () => {
    setError("");
    setDuration(0);
    setActiveContext(null);
    setCallState("connecting");
    setCallHint("Запрашиваем доступ к микрофону");
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Браузер не поддерживает доступ к микрофону");
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      streamRef.current = stream;

      setCallHint("Подключаем ИИ-менеджера");
      const session = await api<TestSession>("/calls/test-session", {
        method: "POST",
        body: JSON.stringify({ lead_name: leadName, scenario }),
      });
      activeTestCallIdRef.current = session.test_call_id;
      setActiveContext({
        pipeline_name: session.pipeline_name,
        stage_name: session.stage_name,
        knowledge_fragments: session.knowledge_fragments,
      });
      const peer = new RTCPeerConnection();
      peerRef.current = peer;
      stream.getTracks().forEach((track) => peer.addTrack(track, stream));
      peer.ontrack = (event) => {
        if (remoteAudioRef.current) remoteAudioRef.current.srcObject = event.streams[0];
      };
      peer.onconnectionstatechange = () => {
        if (peer.connectionState === "failed" || peer.connectionState === "disconnected") {
          setError("Соединение с голосовым ИИ прервано");
          stopCall("error");
        }
      };

      const events = peer.createDataChannel("oai-events");
      events.onopen = () => {
        setCallState("live");
        setCallHint("ИИ-менеджер говорит");
        timerRef.current = setInterval(() => setDuration((value) => value + 1), 1000);
        events.send(JSON.stringify({
          type: "response.create",
          // The session's server-built instructions contain the complete sales
          // protocol. A second miniature prompt here used to override its first
          // line and made the manager greet as an inbound support bot.
          response: {},
        }));
      };
      events.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as {
            type?: string; transcript?: string; error?: { message?: string };
          };
          if (message.type === "input_audio_buffer.speech_started") setCallHint("Вы говорите — ИИ слушает");
          if (message.type === "input_audio_buffer.speech_stopped") setCallHint("ИИ обдумывает ответ");
          if (message.type === "response.output_audio.delta") setCallHint("ИИ-менеджер говорит");
          if (message.type === "conversation.item.input_audio_transcription.completed" && message.transcript) {
            saveCallEvent("lead_transcript", message.transcript);
          }
          if (message.type === "response.output_audio_transcript.done" && message.transcript) {
            saveCallEvent("manager_transcript", message.transcript);
          }
          if (message.type === "error") {
            const detail = message.error?.message ?? "Realtime session error";
            saveCallEvent("technical_error", detail);
            setError("Голосовой ИИ сообщил об ошибке");
          }
        } catch {
          // Non-JSON diagnostic data from the data channel is not part of the transcript.
        }
      };

      const offer = await peer.createOffer();
      await peer.setLocalDescription(offer);
      const answer = await fetch(
        `https://api.openai.com/v1/realtime/calls?model=${encodeURIComponent(session.model)}`,
        {
          method: "POST",
          body: offer.sdp,
          headers: {
            Authorization: `Bearer ${session.client_secret}`,
            "Content-Type": "application/sdp",
          },
        },
      );
      if (!answer.ok) throw new Error("OpenAI Realtime отказал в соединении");
      await peer.setRemoteDescription({ type: "answer", sdp: await answer.text() });
    } catch (reason) {
      const message = reason instanceof DOMException && reason.name === "NotAllowedError"
        ? "Разрешите доступ к микрофону в браузере и попробуйте снова"
        : reason instanceof Error ? reason.message : "Тестовый звонок не запустился";
      setError(message);
      saveCallEvent("technical_error", message);
      stopCall("error");
    }
  };

  const toggleMute = () => {
    const next = !muted;
    streamRef.current?.getAudioTracks().forEach((track) => { track.enabled = !next; });
    setMuted(next);
    setCallHint(next ? "Ваш микрофон выключен" : "Микрофон включён");
  };

  if (!loaded) {
    return <Panel className="flex min-h-64 items-center justify-center gap-2 text-muted"><Loader2 className="animate-spin" size={18} />Загружаем звонки…</Panel>;
  }

  const connected = Boolean(settings?.enabled && settings.outbound_number);
  const active = callState === "connecting" || callState === "live";
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        {[{ label: "В очереди", value: 0, icon: Clock3 }, { label: "Сегодня", value: 0, icon: PhoneCall }, { label: "Завершено", value: 0, icon: History }].map(({ label, value, icon: Icon }) => <Panel key={label} className="flex items-center gap-3 p-4"><span className="grid h-10 w-10 place-items-center rounded-xl bg-subtle text-muted"><Icon size={18} /></span><div><b className="block text-xl text-heading">{value}</b><span className="text-[12px] text-muted">{label}</span></div></Panel>)}
      </div>

      <Panel className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-line p-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2"><span className="grid h-9 w-9 place-items-center rounded-xl bg-info-soft text-solid"><Bot size={18} /></span><div><h2 className="text-[15px] font-bold text-heading">Попробовать звонок с ИИ</h2><p className="text-[12px] text-muted">Вы — лид, ИИ — менеджер по продажам</p></div></div>
          <span className={`w-fit rounded-full border px-2.5 py-1 text-[11px] ${callState === "live" ? "border-accent-border bg-accent-soft text-accent" : callState === "error" ? "border-danger-border bg-danger-soft text-danger" : "border-line text-muted"}`}>{CALL_LABEL[callState]}</span>
        </div>
        <div className="grid gap-5 p-5 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="space-y-4">
            <label className="block"><span className="mb-1.5 block text-[12px] font-medium text-muted">Как вас называть в роли лида <span className="font-normal text-faint">(необязательно)</span></span><input className={FIELD} value={leadName} maxLength={120} disabled={active} onChange={(event) => setLeadName(event.target.value)} placeholder="Например, Александр" /></label>
            <label className="block"><span className="mb-1.5 block text-[12px] font-medium text-muted">Что продаём и цель разговора</span><textarea className={`${FIELD} min-h-24 resize-y`} value={scenario} maxLength={2000} disabled={active} onChange={(event) => setScenario(event.target.value)} placeholder="Например: CRM с ИИ для отдела продаж. Цель — узнать текущий процесс и предложить демонстрацию." /></label>
            <div className="flex flex-wrap gap-2 text-[11.5px]">
              <span className="rounded-full border border-line bg-panel-subtle px-2.5 py-1 text-muted">Начальный этап: {activeContext?.stage_name ?? "Новые"}</span>
              {activeContext && <span className="rounded-full border border-line bg-panel-subtle px-2.5 py-1 text-muted">Воронка: {activeContext.pipeline_name}</span>}
              <span className="rounded-full border border-line bg-panel-subtle px-2.5 py-1 text-muted">База знаний: {activeContext ? `${activeContext.knowledge_fragments} фрагм.` : "подключается автоматически"}</span>
            </div>
            <p className="text-[11.5px] leading-relaxed text-faint">ИИ начинает с настроек этапа «Новые» и использует карту следующих этапов по ходу разговора. Это внутренняя репетиция: карточки лидов и очередь не меняются.</p>
          </div>
          <div className="flex min-h-52 flex-col items-center justify-center rounded-2xl border border-line bg-panel-subtle p-5 text-center">
            <div className={`relative grid h-20 w-20 place-items-center rounded-full ${callState === "live" ? "bg-accent-soft text-accent" : "bg-info-soft text-solid"}`}>
              {callState === "connecting" ? <Loader2 className="animate-spin" size={30} /> : <Bot size={31} />}
              {callState === "live" && <span className="absolute inset-[-7px] animate-pulse rounded-full border border-accent-border" />}
            </div>
            <b className="mt-4 text-[15px] text-heading">{active ? formatDuration(duration) : "ИИ-менеджер"}</b>
            <span className="mt-1 min-h-5 text-[12px] text-muted">{callHint}</span>
            {error && <span className="mt-2 text-[12px] leading-snug text-danger">{error}</span>}
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              {!active ? <Button variant="primary" size="lg" onClick={() => void startCall()}><Play size={16} fill="currentColor" />Начать тест</Button> : <>
                <Button size="lg" onClick={toggleMute}>{muted ? <MicOff size={17} /> : <Mic size={17} />}{muted ? "Включить" : "Выключить"}</Button>
                <Button variant="danger" size="lg" onClick={() => stopCall()}><PhoneOff size={17} />Завершить</Button>
              </>}
            </div>
            <audio ref={remoteAudioRef} autoPlay className="hidden" />
          </div>
        </div>
      </Panel>

      <Panel className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line p-4">
          <div><h2 className="text-[15px] font-bold text-heading">Журнал тестовых разговоров</h2><p className="mt-1 text-[12px] text-muted">Промпт, расшифровка реплик и технические ошибки. Аудио и ключи не сохраняются.</p></div>
          <Button onClick={() => void refreshLogs()} disabled={logsLoading}><RefreshCw size={15} className={logsLoading ? "animate-spin" : ""} />Обновить</Button>
        </div>
        {logError && <p className="px-4 pt-3 text-[12px] text-danger">{logError}</p>}
        {!logsLoading && !logs.length && <div className="grid min-h-40 place-items-center p-6 text-center"><div><ClipboardList className="mx-auto text-faint" size={28} /><b className="mt-3 block text-[14px] text-heading">Тестов ещё не было</b><p className="mt-1 text-[12px] text-muted">После завершения разговора здесь появится его журнал.</p></div></div>}
        <div className="divide-y divide-line">
          {logs.map((log) => <button key={log.id} type="button" className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-panel-subtle" onClick={() => {
            void api<TestCallLogDetail>(`/calls/test-sessions/${log.id}`).then(setSelectedLog).catch((reason) => setLogError(reason instanceof Error ? reason.message : "Не удалось открыть журнал"));
          }}>
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-subtle text-muted"><FileText size={17} /></span>
            <span className="min-w-0 flex-1"><b className="block truncate text-[13px] text-heading">{log.lead_name ? `Тест с ${log.lead_name}` : "Тестовый разговор"}</b><span className="block truncate text-[11.5px] text-muted">{formatDate(log.created_at)} · {log.stage_name} · {log.event_count} репл.</span></span>
            <span className={`rounded-full border px-2 py-1 text-[10px] ${log.status === "FAILED" ? "border-danger-border text-danger" : "border-accent-border text-accent"}`}>{log.status === "FAILED" ? "Ошибка" : log.status === "COMPLETED" ? "Завершён" : "Идёт"}</span>
          </button>)}
        </div>
        {selectedLog && <div className="border-t border-line bg-panel-subtle p-4">
          <div className="flex items-start justify-between gap-3"><div><h3 className="text-[14px] font-bold text-heading">{selectedLog.lead_name ? `Тест с ${selectedLog.lead_name}` : "Тестовый разговор"}</h3><p className="mt-1 text-[12px] text-muted">{selectedLog.pipeline_name} · {selectedLog.stage_name} · {formatDate(selectedLog.created_at)}</p></div><Button onClick={() => setSelectedLog(null)}>Закрыть</Button></div>
          {selectedLog.failure_reason && <p className="mt-3 rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">Ошибка: {selectedLog.failure_reason}</p>}
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <section><h4 className="mb-2 text-[12px] font-bold text-heading">Полный prompt</h4><pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-panel p-3 text-[11px] leading-relaxed text-muted">{selectedLog.prompt}</pre></section>
            <section><h4 className="mb-2 text-[12px] font-bold text-heading">Расшифровка разговора</h4><div className="max-h-[28rem] space-y-2 overflow-auto rounded-xl border border-line bg-panel p-3">{selectedLog.events.length ? selectedLog.events.map((item) => <div key={item.id} className={`rounded-lg p-2.5 text-[12px] ${item.kind === "manager_transcript" ? "bg-info-soft" : item.kind === "technical_error" ? "bg-danger-soft text-danger" : "bg-subtle"}`}><b className="block text-[11px]">{eventLabel(item.kind)}</b><p className="mt-1 whitespace-pre-wrap">{item.text}</p></div>) : <p className="text-[12px] text-muted">Реплик ещё нет. Расшифровка появляется после законченной реплики.</p>}</div></section>
          </div>
        </div>}
      </Panel>

      {!connected && <Panel className="p-6"><div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center"><span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-warn-soft text-warn"><PhoneCall size={22} /></span><div className="flex-1"><h2 className="text-[15px] font-bold text-heading">Телефония не подключена</h2><p className="mt-1 text-[12px] text-muted">Для реальных вызовов настройте провайдера и исходящий номер. Тест ИИ выше работает без телефонного провайдера.</p></div><Link href="/settings?section=telephony" className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg"><Settings2 size={15} />Открыть настройки</Link></div></Panel>}

      <Panel className="overflow-hidden">
        <div className="flex items-center justify-between border-b border-line p-4"><div><h2 className="text-[15px] font-bold text-heading">Очередь звонков</h2><p className="mt-1 text-[12px] text-muted">Здесь появятся запланированные и текущие вызовы.</p></div><span className="rounded-full border border-line px-2.5 py-1 text-[11px] text-muted">Провайдер не подключён</span></div>
        <div className="grid min-h-72 place-items-center px-6 text-center"><div><UserRound size={28} className="mx-auto text-faint" /><b className="mt-3 block text-[14px] text-heading">Звонков пока нет</b><p className="mx-auto mt-2 max-w-md text-[12px] text-muted">После подключения телефонии здесь будут клиент, номер, время, статус и результат разговора.</p></div></div>
      </Panel>
    </div>
  );
}
