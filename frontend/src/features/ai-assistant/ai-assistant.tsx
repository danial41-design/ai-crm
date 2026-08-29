"use client";

import { Bot, CheckCircle2, FileSpreadsheet, Loader2, Paperclip, Send, ShieldAlert, Wrench, X, XCircle } from "lucide-react";
import { ChangeEvent, FormEvent, useEffect, useRef, useState } from "react";
import { PendingActionModal } from "@/components/pending-action-modal";
import { api, readExecutionStream, type ServerEvent } from "@/lib/api";
import type { CommandResult, PendingAction } from "@/lib/contracts";

type ImportPreviewResponse = {
  status: string;
  pending_action_id: string;
  expected_version: number;
  provider: string;
  counts: Record<string, number>;
  warnings: string[];
  preview: Record<string, unknown>;
};

async function fileToBase64(file: File): Promise<string> {
  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return btoa(binary);
}

function importPending(response: ImportPreviewResponse): PendingAction {
  return {
    id: response.pending_action_id,
    version: response.expected_version,
    toolKey: "apply_contacts_import",
    riskLevel: "BULK",
    preview: response.preview,
    warnings: response.warnings,
  };
}

function describeImportPlan(response: ImportPreviewResponse): string {
  const pipeline = (response.preview.pipeline ?? {}) as { mode?: string; name?: string };
  const counts = response.counts;
  const providerNote =
    response.provider === "deterministic_fallback"
      ? " ИИ был недоступен, использовано сопоставление по заголовкам колонок."
      : "";
  const pipelineNote =
    pipeline.mode === "new"
      ? `предложена новая воронка «${pipeline.name}»`
      : `используется выбранная воронка`;
  if (!counts.to_import) {
    return `В файле нет новых клиентов для импорта (дубликатов: ${counts.duplicates_in_crm ?? 0}, без данных: ${counts.invalid ?? 0}).${providerNote}`;
  }
  return (
    `Разобрал файл: ${pipelineNote}, к добавлению ${counts.to_import} из ${counts.rows_total} строк ` +
    `(уже в CRM: ${counts.duplicates_in_crm ?? 0}, без данных: ${counts.invalid ?? 0}). ` +
    `Проверьте план и подтвердите.${providerNote}`
  );
}

type ChatMessage = {
  id: string;
  role: "assistant" | "user";
  text: string;
  createdAt: number;
};
type Progress = { id: number; label: string; state: "active" | "done" | "error" };

function pendingFrom(result: CommandResult): PendingAction | null {
  const step = result.results?.findLast((item) => item.result.status === "confirmation_required");
  if (!step?.result.pending_action_id || step.result.expected_version === undefined) return null;
  return {
    id: step.result.pending_action_id,
    version: step.result.expected_version,
    toolKey: step.tool_key,
    riskLevel: step.result.risk_level,
    preview: step.result.preview ?? {},
    warnings: step.result.warnings,
    expiresAt: step.result.expires_at,
  };
}

function eventLabel(event: ServerEvent): string {
  const tool = typeof event.data.tool_key === "string" ? event.data.tool_key.replaceAll("_", " ") : "инструмент";
  if (event.event === "thinking") return "Запрос принят";
  if (event.event === "tool_started") return `Выполняется: ${tool}`;
  if (event.event === "tool_progress") return typeof event.data.message === "string" ? event.data.message : `Прогресс: ${tool}`;
  if (event.event === "tool_completed") return `Готово: ${tool}`;
  if (event.event === "confirmation_required") return `Ожидает подтверждения: ${tool}`;
  if (event.event === "error") return typeof event.data.message === "string" ? event.data.message : "Ошибка выполнения";
  return "Выполнение завершено";
}

async function consumeExecution(executionId: string, onEvent: (event: ServerEvent) => void) {
  let resumeAfter = 0;
  let terminal = false;
  for (let attempt = 0; attempt < 3 && !terminal; attempt += 1) {
    try {
      resumeAfter = await readExecutionStream(executionId, (event) => {
        terminal = event.event === "completed" || (event.event === "error" && event.data.terminal === true);
        onEvent(event);
      }, undefined, resumeAfter);
    } catch (reason) {
      if (attempt === 2) throw reason;
    }
  }
  if (!terminal) throw new Error("Execution stream завершился без terminal event.");
}

function messageTime(value: number): string {
  const date = new Date(value);
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  return date.toLocaleString("ru-RU", {
    ...(sameDay ? {} : { day: "2-digit", month: "2-digit" }),
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function AIAssistant({ className = "", compact = false, initialDraft = "" }: { className?: string; compact?: boolean; initialDraft?: string }) {
  const [messages, setMessages] = useState<ChatMessage[]>(() => [
    {
      id: "welcome",
      role: "assistant",
      text:
        "Что сделать в CRM? Для изменений я покажу точный preview. Можно приложить CSV или Excel (.xlsx) со " +
        "списком клиентов (значок скрепки) — после этого я спрошу про ваш бизнес и по описанию настрою " +
        "воронку, этапы и импортирую клиентов.",
      createdAt: Date.now(),
    },
  ]);
  const [progress, setProgress] = useState<Progress[]>([]);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [conversationId, setConversationId] = useState<string>();
  const [busy, setBusy] = useState(false);
  //  Attached but not yet sent: the file waits here until the operator answers
  //  the "tell me about your business" follow-up, so the import always carries
  //  real context instead of running on an empty business_context.
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const conversationEndRef = useRef<HTMLDivElement>(null);

  // The backend already keeps every command and reply (AIConversation /
  // AIConversationMessage); only the panel's own React state was ephemeral, so a
  // page reload looked like the conversation had vanished. Restore the most
  // recent conversation once on mount instead of always starting from the
  // welcome message.
  useEffect(() => {
    void (async () => {
      try {
        const conversations = await api<Array<{ id: string; updated_at: string }>>(
          "/ai/conversations",
        );
        const latest = conversations[0];
        if (!latest) return;
        const history = await api<
          Array<{ id: string; role: "user" | "assistant"; content: string; created_at: string }>
        >(`/ai/conversations/${latest.id}/messages`);
        if (history.length === 0) return;
        setConversationId(latest.id);
        setMessages(
          history.map((item) => ({
            id: item.id,
            role: item.role,
            text: item.content,
            createdAt: new Date(item.created_at).getTime(),
          })),
        );
      } catch {
        // No prior conversation, or it failed to load — the welcome message
        // already covers that case, so this is silently non-fatal.
      }
    })();
    // Runs once per mount: restoring history must not re-fire on later state
    // changes (e.g. every new message would otherwise re-trigger the fetch).
  }, []);

  useEffect(() => {
    conversationEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, progress]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const message = String(new FormData(event.currentTarget).get("message") ?? "").trim();
    if (!message || busy) return;
    event.currentTarget.reset();
    if (pendingFile) {
      const file = pendingFile;
      setPendingFile(null);
      await runImport(file, message);
      return;
    }
    setBusy(true);
    setProgress([]);
    setMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "user", text: message, createdAt: Date.now() },
    ]);
    try {
      const result = await api<CommandResult>("/ai/commands", {
        method: "POST",
        body: JSON.stringify({ message, conversation_id: conversationId ?? null }),
      });
      setConversationId(result.conversation_id);
      await consumeExecution(result.execution_id, (serverEvent) => {
        const isError = serverEvent.event === "error";
        const terminal =
          serverEvent.event === "completed" ||
          (isError && serverEvent.data.terminal === true);
        setProgress((current) => [
          ...current.map((item) => ({
            ...item,
            state: item.state === "active" ? ("done" as const) : item.state,
          })),
          {
            id: serverEvent.id,
            label: eventLabel(serverEvent),
            state: isError ? "error" : terminal ? "done" : "active",
          },
        ]);
      });
      const action = pendingFrom(result);
      if (action) setPending(action);
      const text =
        result.status === "clarification_required"
          ? result.question ?? "Нужно уточнение."
          : result.status === "failed"
            ? result.error?.message ?? result.response ?? "Команда завершилась ошибкой."
            : result.response ??
              (action ? "Проверьте preview и подтвердите действие." : "Команда выполнена.");
      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "assistant", text, createdAt: Date.now() },
      ]);
    } catch (reason) {
      const text = reason instanceof Error ? reason.message : "Команду выполнить не удалось.";
      setProgress((current) => [...current, { id: Date.now(), label: text, state: "error" }]);
      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "assistant", text, createdAt: Date.now() },
      ]);
    } finally {
      setBusy(false);
    }
  }

  function handleImportFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || busy) return;
    setPendingFile(file);
    setMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "user", text: `📎 ${file.name}`, createdAt: Date.now() },
      {
        id: crypto.randomUUID(),
        role: "assistant",
        text:
          "Расскажите про ваш бизнес и цель — чем занимаетесь, откуда приходят клиенты, что для вас " +
          "значит «сделка закрыта». По этому описанию я настрою этапы воронки и импортирую клиентов " +
          "из файла.",
        createdAt: Date.now(),
      },
    ]);
    const input = formRef.current?.elements.namedItem("message");
    if (input instanceof HTMLInputElement) input.focus();
  }

  async function runImport(file: File, businessContext: string) {
    setBusy(true);
    setMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "user", text: businessContext, createdAt: Date.now() },
    ]);
    try {
      const csv_base64 = await fileToBase64(file);
      const response = await api<ImportPreviewResponse>("/csv-import/preview", {
        method: "POST",
        body: JSON.stringify({ csv_base64, filename: file.name, business_context: businessContext }),
      });
      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          text: describeImportPlan(response),
          createdAt: Date.now(),
        },
      ]);
      if (response.counts.to_import > 0) setPending(importPending(response));
    } catch (reason) {
      const text = reason instanceof Error ? reason.message : "Не удалось разобрать файл.";
      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "assistant", text, createdAt: Date.now() },
      ]);
    } finally {
      setBusy(false);
    }
  }

  function fillExample(example: string) {
    const input = formRef.current?.elements.namedItem("message");
    if (input instanceof HTMLInputElement) {
      input.value = example;
      input.focus();
    }
  }

  return (
    <section className={`flex min-h-0 flex-col ${className}`} aria-label="AI assistant">
      <div className="flex items-center gap-3 border-b border-line p-4">
        <span className="grid h-10 w-10 place-items-center rounded-xl bg-solid text-solid-fg">
          <Bot size={20} />
        </span>
        <div>
          <h2 className="text-[15px] font-bold text-heading">AI Operator</h2>
          <p className="text-[11px] text-muted">Tenant-aware · RBAC · HITL</p>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-4">
        <div className="space-y-3">
          {messages.map((message) => (
            <div
              key={message.id}
              className={`max-w-[88%] whitespace-pre-wrap rounded-2xl p-3 text-sm leading-relaxed ${
                message.role === "user"
                  ? "ml-auto bg-solid text-solid-fg"
                  : "bg-subtle text-fg"
              }`}
            >
              {message.text}
              <span className="mt-1 block text-[10px] opacity-55">
                {messageTime(message.createdAt)}
              </span>
            </div>
          ))}
        </div>
        {progress.length > 0 && (
          <div className="mt-4 rounded-xl border border-line bg-subtle p-3">
            <p className="mb-2 text-xs font-bold uppercase tracking-wide text-muted">
              Execution stream
            </p>
            {progress.map((item) => (
              <div key={item.id} className="flex items-center gap-2 py-1 text-xs">
                {item.state === "active" ? (
                  <Loader2 className="animate-spin text-warn" size={14} />
                ) : item.state === "error" ? (
                  <XCircle className="text-danger" size={14} />
                ) : item.label.includes("Выполняется") || item.label.includes("Готово") ? (
                  <Wrench className="text-accent" size={14} />
                ) : (
                  <CheckCircle2 className="text-accent" size={14} />
                )}
                <span>{item.label}</span>
              </div>
            ))}
          </div>
        )}
        {!compact && messages.length === 1 && (
          <div className="mt-5 grid gap-2">
            {[
              "Покажи мои горячие лиды",
              "Переведи лид в следующий этап",
              "Почему продажи упали в этом месяце?",
            ].map((example) => (
              <button
                key={example}
                onClick={() => fillExample(example)}
                className="rounded-xl border border-line p-3 text-left text-[13px] text-fg hover:bg-hovered"
              >
                {example}
              </button>
            ))}
          </div>
        )}
        <div ref={conversationEndRef} />
      </div>
      {pendingFile && (
        <div className="flex items-center gap-2 border-t border-line bg-subtle px-4 py-2 text-[12px] text-fg">
          <FileSpreadsheet size={14} className="shrink-0 text-muted" />
          <span className="min-w-0 flex-1 truncate">
            {pendingFile.name} — опишите бизнес ниже, чтобы продолжить импорт
          </span>
          <button
            type="button"
            aria-label="Отменить прикреплённый файл"
            onClick={() => setPendingFile(null)}
            className="shrink-0 rounded-lg p-1 text-muted hover:bg-hovered hover:text-fg"
          >
            <X size={14} />
          </button>
        </div>
      )}
      <form ref={formRef} onSubmit={submit} className="flex gap-2 border-t border-line p-3">
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          className="hidden"
          onChange={handleImportFile}
        />
        <button
          type="button"
          aria-label="Импортировать клиентов из CSV или Excel"
          title="Импортировать клиентов из CSV или Excel"
          disabled={busy}
          onClick={() => fileInputRef.current?.click()}
          className="rounded-xl border border-line px-3 text-muted transition-colors hover:bg-hovered hover:text-fg"
        >
          <Paperclip size={18} />
        </button>
        <input
          name="message"
          defaultValue={initialDraft}
          disabled={busy}
          className="min-w-0 flex-1 rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none placeholder:text-muted focus:border-line-strong"
          placeholder={pendingFile ? "Расскажите про ваш бизнес и цель…" : "Команда для CRM…"}
          autoComplete="off"
        />
        <button
          aria-label="Отправить"
          disabled={busy}
          className="rounded-xl bg-solid px-3 text-solid-fg transition-colors hover:bg-solid-hover"
        >
          {busy ? <Loader2 className="animate-spin" size={18} /> : <Send size={18} />}
        </button>
      </form>
      <div className="flex items-center gap-2 border-t border-line px-4 py-2 text-[11px] text-muted">
        <ShieldAlert size={13} />
        Изменения выполняются только backend-инструментами.
      </div>
      <PendingActionModal
        action={pending}
        onClose={() => setPending(null)}
        onResolved={(decision) => {
          setPending(null);
          setMessages((current) => [
            ...current,
            {
              id: crypto.randomUUID(),
              role: "assistant",
              text:
                decision === "confirmed"
                  ? "Действие подтверждено и выполнено backend-сервисом."
                  : "Действие отменено. Изменений нет.",
              createdAt: Date.now(),
            },
          ]);
        }}
      />
    </section>
  );
}
