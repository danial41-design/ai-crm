"use client";

import { Loader2, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ActionSelect, CustomSelect } from "@/components/ui/custom-select";
import type {
  FollowupDefaults, ScenarioNextAction, ScenarioRule, Stage, StageAgentConfig, StageVocabulary,
} from "@/lib/contracts";

const TRIGGERS: Record<string, string> = {
  price_requested: "Просит цену или расчёт",
  materials_requested: "Просит прайс, презентацию или материалы",
  high_interest: "Есть интерес / хочет обсудить",
  trial_agreed: "Согласен на демо, встречу или созвон",
  objection: "Возражение или сомнение",
  will_review: "Посмотрит позже",
  no_current_need: "Сейчас нет потребности",
  reschedule_requested: "Просит перенести разговор",
  client_time_requested: "Просит написать в указанную дату / время",
  hard_refusal: "Явный отказ",
  never_contact: "Просит больше не писать",
  wrong_contact: "Неверный контакт",
  acknowledgement: "Короткий ответ: «ок», «понял», «спасибо»",
  neutral: "Нейтральный вопрос или сообщение",
  facts_learned: "Сообщил важную информацию",
  moved_closed: "Сделка уже закрыта",
};
const NEXT_ACTIONS: Record<ScenarioNextAction, string> = {
  after_delay: "Ждать X минут → напомнить",
  stage_interval: "Ждать → напоминать по интервалу этапа",
  progressive: "Ждать → напоминать прогрессивно",
  client_time: "Ждать до даты клиента → написать",
  transition: "Переход",
  stop: "Не писать первым",
};
const STOP_RESPONSES = new Set(["stop", "reply_stop", "handoff"]);
const STOP_TRIGGERS = new Set(["hard_refusal", "never_contact", "wrong_contact", "moved_closed"]);
const field = "min-w-0 w-full rounded-lg border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none focus:border-line-strong";
const label = "block space-y-1 text-[12px] text-muted";

function normalizeRule(rule: ScenarioRule): ScenarioRule {
  const action = ["dont_rush", "progressive", "defer"].includes(rule.action) ? "reply" : rule.action;
  const stopped = STOP_RESPONSES.has(action) || STOP_TRIGGERS.has(rule.trigger);
  const next_action = stopped ? "stop" : rule.next_action === "transition" ? "stage_interval" : rule.next_action ?? "stage_interval";
  return { ...rule, action, next_action, after_wait_action: rule.after_wait_action ?? "stage_interval", target_stage: stopped ? null : rule.target_stage };
}
function newRule(trigger: string): ScenarioRule {
  return normalizeRule({
    trigger,
    action: STOP_TRIGGERS.has(trigger) || ["acknowledgement", "client_time_requested"].includes(trigger)
      ? "silent" : "reply",
    next_action: trigger === "client_time_requested" ? "client_time" : "stage_interval",
    template: null, target_stage: null,
    schedule: { mode: "preserve", delay_value: null, delay_unit: null, sequence: [] }, instruction: "",
  });
}
function customEventId(): string {
  return "event_" + Array.from(crypto.getRandomValues(new Uint32Array(4)),
    (part) => part.toString(16).padStart(8, "0")).join("");
}
function eventText(rule: ScenarioRule): string {
  return rule.event_description || TRIGGERS[rule.trigger] ||
    (rule.trigger.startsWith("event_") ? "" : rule.trigger.replaceAll("_", " "));
}
function savedRule(rule: ScenarioRule): ScenarioRule {
  const normalized = normalizeRule(rule);
  const description = eventText(rule).trim();
  return { ...normalized, event_description: description === TRIGGERS[rule.trigger] ? "" : description };
}
function cleanTouchForSave(touch: StageAgentConfig["touch"]) {
  const { initial_delay_minutes: _removedFirstTouchDelay, ...saved } = touch as typeof touch & {
    initial_delay_minutes?: unknown;
  };
  // The stage now has one fixed interval in days. Clearing historical ladders
  // makes delay_hours the only schedule source after the next save.
  return { ...saved, sequence_days: [], quiet_hours: null };
}

export function StageAgentEditorModal({
  stage, siblingStageNames, vocabulary, onClose, onSaved,
}: {
  stage: Stage; siblingStageNames: string[]; vocabulary: StageVocabulary;
  onClose: () => void; onSaved: (stage: Stage) => void;
}) {
  const preset = vocabulary.stage_presets?.find((item) =>
    stage.type === "WON" || stage.type === "LOST"
      ? item.type === stage.type
      : item.type === stage.type && item.name === stage.name,
  );
  const initial = (stage.settings?.ai as StageAgentConfig | undefined) ?? preset?.ai ?? vocabulary.defaults;
  const [config, setConfig] = useState<StageAgentConfig>(() => ({
    ...vocabulary.defaults, ...initial, touch: { ...vocabulary.defaults.touch, ...initial.touch },
    // An explicitly empty list is a saved user choice, especially on closed stages.
    scenarios: (initial.scenarios ?? []).map(normalizeRule),
  }));
  const [defaults, setDefaults] = useState<FollowupDefaults | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    api<{ autopilot: FollowupDefaults }>("/organizations/current")
      .then((result) => { if (current) setDefaults(result.autopilot); })
      .catch(() => { /* General settings remain available in their own tab. */ });
    return () => { current = false; };
  }, []);
  function update(patch: Partial<StageAgentConfig>) {
    setConfig((previous) => ({ ...previous, ...patch }));
  }
  function applyPreset() {
    if (!preset) return;
    const missing = preset.ai.scenarios.flatMap((rule) =>
      rule.target_stage && !siblingStageNames.includes(rule.target_stage) ? [rule.target_stage] : [],
    );
    if (missing.length) {
      setError("Для базовых переходов нужны этапы: " + [...new Set(missing)].join(", "));
      return;
    }
    if (!window.confirm("Заменить цель и все сценарии этого этапа базовыми? Изменения вступят в силу только после сохранения.")) return;
    const base = structuredClone(preset.ai);
    update({
      goal: base.goal,
      scenarios: base.scenarios.map(normalizeRule),
      questions_enabled: base.questions_enabled,
      required_fields: [], strategy_steps: [], transition: base.transition,
      ...(stage.type !== "OPEN" ? { ai_enabled: false, touch: { ...config.touch, enabled: false } } : {}),
    });
    setError("");
  }
  function updateRule(index: number, patch: Partial<ScenarioRule>) {
    setConfig((previous) => ({
      ...previous,
      scenarios: previous.scenarios.map((rule, i) => i === index ? normalizeRule({ ...rule, ...patch }) : rule),
    }));
  }
  function updateEvent(index: number, description: string) {
    const rule = config.scenarios[index];
    // Renaming a built-in event must not keep its old classification semantics.
    updateRule(index, {
      trigger: TRIGGERS[rule.trigger] ? customEventId() : rule.trigger,
      event_description: description,
    });
  }
  function describeNext(rule: ScenarioRule): string {
    if (!config.touch.enabled) return "Плановые касания на этапе выключены. Этот план начнёт работать после их включения.";
    const continuation = rule.after_wait_action === "progressive"
      ? "Это будет первое напоминание прогрессивной цепочки; затем паузы со второго интервала из общих настроек."
      : "После отправки — интервал и лимит этапа.";
    switch (rule.next_action) {
      case "after_delay":
        return "Ждём ответа " + (defaults?.followup_delay_minutes ?? "X") + " мин. Если клиент молчит — отправляем напоминание. " + continuation;
      case "progressive":
        return defaults
          ? "Ждём ответа " + defaults.progressive_intervals_days[0] + " дн. Затем, если клиент молчит, напоминания с паузами " + defaults.progressive_intervals_days.join(" → ") +
            " дн. Первое число — ожидание после ответа ИИ, остальные — после успешной отправки. " +
            "После последнего ждём ещё " + defaults.progressive_final_wait_days + " дн., затем " + (defaults.delete_after_progressive ? "удаляем лид по общей настройке." : "сохраняем лид в архиве с историей.")
          : "Интервалы, срок ожидания и удаление задаются в общих настройках.";
      case "client_time":
        return "До даты клиента не пишем. Если дата непонятна — в карточке и фильтре появится «Нужно уточнить дату». " + continuation;
      case "transition":
        return "Только выбранный этап; дальше действуют его настройки. Разрешение на переход проверяет backend.";
      case "stop":
        return STOP_RESPONSES.has(rule.action) || STOP_TRIGGERS.has(rule.trigger)
          ? "ИИ и все касания выключаются для этого лида."
          : "Новых касаний не будет; ИИ продолжит отвечать, если клиент напишет сам.";
      default:
        if (rule.target_stage) return "Ждём ответа по интервалу выбранного этапа. Повторы — до его лимита; неудачный переход сохраняет план на текущем этапе.";
        return config.touch.max_touches === 0 ? "Напоминания выключены: лимит равен 0." : "Если клиент не ответил: писать каждые " + Math.max(1, Math.round(config.touch.delay_hours / 24)) + " дн., всего не более " + config.touch.max_touches + " сообщений. Затем прекратить напоминания; лид не удалять. Часы отправки — из общих настроек.";
    }
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (config.scenarios.some((rule) => rule.next_action === "transition" && !rule.target_stage)) {
      setError("Выберите целевой этап."); return;
    }
    if (new Set(config.scenarios.map((rule) => rule.trigger)).size !== config.scenarios.length) {
      setError("Один триггер не может встречаться в нескольких сценариях."); return;
    }
    const descriptions = config.scenarios.map((rule) => eventText(rule).trim().replace(/\s+/g, " ").toLocaleLowerCase());
    if (descriptions.some((text) => !text)) {
      setError("Опишите событие для каждого сценария."); return;
    }
    if (new Set(descriptions).size !== descriptions.length) {
      setError("Одинаковое событие не должно иметь несколько сценариев."); return;
    }
    setBusy(true); setError("");
    try {
      const updated = await api<Stage>("/pipelines/stages/" + stage.id, {
        method: "PATCH",
        body: JSON.stringify({
          settings: { ...stage.settings, ai: {
            ...config, required_fields: [],
            strategy_steps: [],
            scenarios: config.scenarios.map(savedRule),
            touch: cleanTouchForSave(config.touch),
            transition: { ...config.transition, on_complete: "stay", target_stage: null,
              require_all_fields: false, require_confirmation: false },
          } },
          reason: "Updated explicit scenario responses and follow-up actions",
        }),
      });
      onSaved(updated);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить настройки.");
    } finally { setBusy(false); }
  }
  return (
    <div className="fixed inset-0 z-[70] grid place-items-center bg-black/55 p-4 backdrop-blur-sm">
      <form onSubmit={(event) => void save(event)} role="dialog" aria-modal="true" aria-labelledby="stage-agent-title"
        className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-raised">
        <header className="flex items-center justify-between border-b border-line p-5">
          <div><p className="text-[11px] font-bold uppercase tracking-wide text-muted">Настройки ИИ · этап</p>
            <h2 id="stage-agent-title" className="text-[17px] font-bold text-heading">{stage.name}</h2></div>
          <button type="button" aria-label="Закрыть" onClick={onClose} disabled={busy} className="rounded-lg p-2 text-muted hover:bg-hovered"><X size={18} /></button>
        </header>
        <div className="custom-scrollbar min-h-0 min-w-0 flex-1 space-y-5 overflow-y-auto p-5">
          <section className="flex flex-wrap items-end gap-x-5 gap-y-3 rounded-xl border border-line p-4">
            <label className="flex items-center gap-2 text-[13px] font-semibold">
              <input type="checkbox" checked={config.ai_enabled} onChange={(e) => update({ ai_enabled: e.target.checked })} />Автоответы
            </label>
            <label className="flex items-center gap-2 text-[13px] font-semibold">
              <input type="checkbox" checked={config.touch.enabled} onChange={(e) => update({ touch: { ...config.touch, enabled: e.target.checked } })} />Плановые касания
            </label>
            <label className={`${label} min-w-48`}>Остановиться после напоминаний
              <input type="number" min={0} max={20} value={config.touch.max_touches}
                onChange={(e) => update({ touch: { ...config.touch, max_touches: Number(e.target.value) } })} className={field} />
            </label>
            <p className="basis-full text-[12px] text-muted">Автоответы отвечают на входящие сообщения. Плановые касания пишут первыми по интервалу этапа. Это независимые переключатели.</p>
          </section>
          <label className={label}>Цель этапа
            <textarea rows={2} required={config.ai_enabled || config.touch.enabled} maxLength={500} value={config.goal}
              onChange={(e) => update({ goal: e.target.value })} className={field} />
          </label>
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14px] font-bold text-heading">Сценарии: ответ сейчас и ожидание клиента</h3>
              {preset && <button type="button" className="text-[12px] font-semibold text-accent hover:underline"
                onClick={applyPreset}>
                Базовые цель и сценарии
              </button>}
            </div>
            <p className="text-[12px] text-muted">Пока ждём ответа, ИИ не пишет повторно. Если клиент ответил — прежнее напоминание отменяется и выбирается новый сценарий. Часы отправки, X минут и прогрессивные интервалы — в общих настройках.</p>
            <p className="text-[12px] text-muted">Опишите, как понять событие, и приведите примеры фраз клиента. ИИ сопоставляет их по смыслу. Если подходят несколько сценариев, выбирается самый конкретный, а при равном совпадении — первый в списке.</p>
            {config.scenarios.length === 0 && <p className="rounded-xl border border-line p-3 text-[12px] text-muted">
              {stage.type === "WON" || stage.type === "LOST"
                ? "Конечный этап: базовых сценариев нет, автоматическое привлечение завершено."
                : "Сценариев нет. Добавьте свой или загрузите базовые цель и сценарии."}
            </p>}
            {config.scenarios.map((rule, index) => {
              const isHandoffTrigger = STOP_TRIGGERS.has(rule.trigger);
              const stopped = isHandoffTrigger || STOP_RESPONSES.has(rule.action);
              return <div key={index} className="space-y-3 rounded-xl border border-line p-3">
                <div className="grid items-end gap-3 md:grid-cols-[1.25fr_1fr_1.15fr_auto]">
                  <label className={label}>Как ИИ поймёт событие
                    <textarea rows={3} required maxLength={500} value={eventText(rule)}
                      placeholder="Например: возражает о цене — «дорого», «есть дешевле», просит скидку."
                      onChange={(e) => updateEvent(index, e.target.value)} className={field} />
                  </label>
                  <label className={label}>Ответ сейчас
                    <ActionSelect
                      value={rule.action}
                      onChange={(newAction) => updateRule(index, {
                        action: newAction as ScenarioRule["action"],
                        template: newAction === "send_template" ? rule.template : null,
                      })}
                      allowedActions={isHandoffTrigger
                        ? ["reply_stop", "stop", "handoff", "silent"]
                        : undefined}
                    />
                  </label>
                  <label className={label}>Если клиент не ответит
                    <CustomSelect
                      value={rule.next_action ?? "stage_interval"}
                      disabled={stopped}
                      onChange={(newAction) => updateRule(index, {
                        next_action: newAction as ScenarioNextAction,
                      })}
                      options={Object.entries(NEXT_ACTIONS).filter(([value]) => value !== "transition").map(([value, label]) => ({ value, label }))}
                    />
                  </label>
                  <button type="button" aria-label="Удалить сценарий"
                    onClick={() => update({ scenarios: config.scenarios.filter((_, i) => i !== index) })}
                    className="rounded-lg border border-line p-2.5 text-muted hover:bg-hovered"><Trash2 size={15} /></button>
                </div>
                {!stopped && ["after_delay", "client_time"].includes(rule.next_action ?? "") && <label className={label}>После напоминания, если ответа всё ещё нет
                  <CustomSelect value={rule.after_wait_action ?? "stage_interval"}
                    onChange={(value) => updateRule(index, { after_wait_action: value as ScenarioRule["after_wait_action"] })}
                    options={[{ value: "stage_interval", label: "Продолжить по интервалу этапа" }, { value: "progressive", label: "Продолжить прогрессивно" }]} />
                </label>}
                {!stopped && <label className={label}>Изменить этап сейчас — независимо от ожидания
                  <CustomSelect
                    value={rule.target_stage ?? ""}
                    placeholder="Не менять этап"
                    onChange={(targetStage) => updateRule(index, { target_stage: targetStage || null })}
                    options={[{ value: "", label: "Не менять этап" }, ...siblingStageNames.map((name) => ({ value: name, label: name }))]}
                  />
                </label>}
                {rule.action === "send_template" && <label className={label}>Имя шаблона
                  <input required value={rule.template ?? ""} onChange={(e) => updateRule(index, { template: e.target.value })} className={field} />
                </label>}
                {rule.action === "reply_stop" && <label className={label}>Текст последнего ответа (необязательно)
                  <input value={rule.instruction} onChange={(e) => updateRule(index, { instruction: e.target.value })} className={field} />
                </label>}
                {rule.action === "reply" && <label className={label}>Как отвечать в этом сценарии (необязательно)
                  <textarea rows={2} maxLength={2000} value={rule.instruction}
                    onChange={(e) => updateRule(index, { instruction: e.target.value })} className={field} />
                </label>}
                <p className={rule.next_action === "progressive" && defaults?.delete_after_progressive ? "text-[12px] text-warn" : "text-[12px] text-muted"}>{describeNext(rule)}</p>
              </div>;
            })}
            <button type="button" disabled={config.scenarios.length >= vocabulary.limits.scenarios}
              onClick={() => {
                update({ scenarios: [...config.scenarios, { ...newRule(customEventId()), event_description: "" }] });
              }} className="inline-flex items-center gap-1 text-[12px] font-semibold text-accent disabled:opacity-50">
              <Plus size={14} />Добавить сценарий
            </button>
          </section>
          {error && <p role="alert" className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">{error}</p>}
        </div>
        <footer className="flex justify-end gap-2 border-t border-line p-5">
          <button type="button" onClick={onClose} disabled={busy} className="rounded-xl border border-line px-4 py-2.5 text-[13px] font-semibold">Отмена</button>
          <button type="submit" disabled={busy} className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg disabled:opacity-60">
            {busy && <Loader2 className="animate-spin" size={15} />}Сохранить
          </button>
        </footer>
      </form>
    </div>
  );
}
