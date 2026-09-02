"use client";

import { Loader2, Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import type {
  RequiredField,
  ScenarioRule,
  Stage,
  StageAgentConfig,
  StageVocabulary,
} from "@/lib/contracts";

const SCOPE_LABELS: Record<string, string> = {
  organization: "организация (навсегда)",
  contact: "контакт (навсегда)",
  lead: "сделка (только эта)",
};

const ACTION_LABELS: Record<string, string> = {
  reply: "ответить",
  send_template: "отправить шаблон",
  reply_stop: "ответить и остановиться",
  stop: "остановиться молча",
  silent: "промолчать",
  defer: "отложить ответ",
  dont_rush: "не торопить",
  progressive: "постепенно",
  handoff: "передать человеку",
};

const SAFETY_ACTIONS = ["stop", "reply_stop", "handoff", "silent"] as const;

function emptyRequiredField(): RequiredField {
  return {
    key: "",
    label: "",
    scope: "lead",
    question: "",
    question_key: "",
    priority: 100,
    accept_inferred: false,
    min_confidence: 0.8,
    clarify_conflict: false,
    askable: true,
  };
}

function emptyScenarioRule(): ScenarioRule {
  return {
    trigger: "neutral",
    action: "reply",
    template: null,
    target_stage: null,
    schedule: { mode: "preserve", delay_value: null, delay_unit: null, sequence: [] },
    instruction: "",
  };
}

function input(className = "") {
  return `rounded-lg border border-line bg-subtle px-2.5 py-1.5 text-[13px] text-fg outline-none focus:border-line-strong ${className}`;
}

export function StageAgentEditorModal({
  stage,
  siblingStageNames,
  vocabulary,
  onClose,
  onSaved,
}: {
  stage: Stage;
  siblingStageNames: string[];
  vocabulary: StageVocabulary;
  onClose: () => void;
  onSaved: (stage: Stage) => void;
}) {
  const initial = (stage.settings?.ai as StageAgentConfig | undefined) ?? vocabulary.defaults;
  const [config, setConfig] = useState<StageAgentConfig>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function update(patch: Partial<StageAgentConfig>) {
    setConfig((current) => ({ ...current, ...patch }));
  }

  function updateField(index: number, patch: Partial<RequiredField>) {
    setConfig((current) => ({
      ...current,
      required_fields: current.required_fields.map((item, i) =>
        i === index ? { ...item, ...patch } : item,
      ),
    }));
  }

  function updateRule(index: number, patch: Partial<ScenarioRule>) {
    setConfig((current) => ({
      ...current,
      scenarios: current.scenarios.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    }));
  }

  async function save() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api<Stage>(`/pipelines/stages/${stage.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          settings: { ...stage.settings, ai: config },
          reason: "Updated AI stage configuration",
        }),
      });
      onSaved(updated);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сохранить настройки не удалось.");
    } finally {
      setBusy(false);
    }
  }

  const safetyTriggers = new Set(
    vocabulary.triggers.filter((item) => item.safety).map((item) => item.value),
  );

  return (
    <div className="fixed inset-0 z-[70] grid place-items-center bg-black/55 p-4 backdrop-blur-sm">
      <section
        role="dialog"
        aria-modal="true"
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-raised"
      >
        <div className="flex items-center justify-between border-b border-line p-5">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wide text-muted">
              Настройки ИИ · этап
            </p>
            <h2 className="text-[17px] font-bold text-heading">{stage.name}</h2>
          </div>
          <button
            aria-label="Закрыть"
            onClick={onClose}
            disabled={busy}
            className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
          >
            <X size={18} />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-5 overflow-auto p-5">
          <div className="flex flex-wrap gap-4">
            <label className="flex items-center gap-2 text-[13px] font-semibold">
              <input
                type="checkbox"
                checked={config.ai_enabled}
                onChange={(e) => update({ ai_enabled: e.target.checked })}
              />
              ИИ ведёт этот этап
            </label>
            <label className="flex items-center gap-2 text-[13px] font-semibold">
              <input
                type="checkbox"
                checked={config.questions_enabled}
                onChange={(e) => update({ questions_enabled: e.target.checked })}
              />
              Может задавать уточняющие вопросы
            </label>
          </div>

          {config.ai_enabled && (
            <>
              <div>
                <label className="text-[12px] font-bold uppercase tracking-wide text-muted">
                  Цель этапа
                </label>
                <textarea
                  rows={2}
                  value={config.goal}
                  onChange={(e) => update({ goal: e.target.value })}
                  placeholder="Что ИИ должен получить от клиента на этом этапе"
                  className={input("mt-1 w-full")}
                />
              </div>

              <StrategySteps
                steps={config.strategy_steps}
                onChange={(strategy_steps) => update({ strategy_steps })}
                limit={vocabulary.limits.strategy_steps}
              />

              <RequiredFields
                fields={config.required_fields}
                onChange={(required_fields) => update({ required_fields })}
                onUpdate={updateField}
                onAdd={() =>
                  update({ required_fields: [...config.required_fields, emptyRequiredField()] })
                }
                limit={vocabulary.limits.required_fields}
              />

              <Scenarios
                rules={config.scenarios}
                onChange={(scenarios) => update({ scenarios })}
                onUpdate={updateRule}
                onAdd={() => update({ scenarios: [...config.scenarios, emptyScenarioRule()] })}
                vocabulary={vocabulary}
                safetyTriggers={safetyTriggers}
                siblingStageNames={siblingStageNames}
                limit={vocabulary.limits.scenarios}
              />

              <Transition
                value={config.transition}
                onChange={(transition) => update({ transition })}
                onComplete={vocabulary.on_complete}
                siblingStageNames={siblingStageNames}
              />

              <Touch value={config.touch} onChange={(touch) => update({ touch })} />
            </>
          )}

          {error && (
            <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
              {error}
            </p>
          )}
        </div>

        <div className="flex justify-end gap-2 border-t border-line p-5">
          <button
            onClick={onClose}
            disabled={busy}
            className="rounded-xl border border-line px-4 py-2.5 text-[13px] font-semibold hover:bg-hovered"
          >
            Отмена
          </button>
          <button
            onClick={() => void save()}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2.5 text-[13px] font-bold text-solid-fg hover:bg-solid-hover disabled:opacity-60"
          >
            {busy && <Loader2 className="animate-spin" size={15} />}
            Сохранить
          </button>
        </div>
      </section>
    </div>
  );
}

function StrategySteps({
  steps,
  onChange,
  limit,
}: {
  steps: string[];
  onChange: (steps: string[]) => void;
  limit: number;
}) {
  return (
    <div>
      <label className="text-[12px] font-bold uppercase tracking-wide text-muted">
        Стратегия (шаги по порядку)
      </label>
      <div className="mt-1 space-y-1.5">
        {steps.map((step, index) => (
          <div key={index} className="flex gap-2">
            <input
              value={step}
              onChange={(e) =>
                onChange(steps.map((item, i) => (i === index ? e.target.value : item)))
              }
              className={input("flex-1")}
            />
            <button
              type="button"
              aria-label="Удалить шаг"
              onClick={() => onChange(steps.filter((_, i) => i !== index))}
              className="rounded-lg border border-line px-2 text-muted hover:bg-hovered"
            >
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>
      {steps.length < limit && (
        <button
          type="button"
          onClick={() => onChange([...steps, ""])}
          className="mt-2 inline-flex items-center gap-1 text-[12px] font-semibold text-accent hover:underline"
        >
          <Plus size={13} /> Добавить шаг
        </button>
      )}
    </div>
  );
}

function RequiredFields({
  fields,
  onChange,
  onUpdate,
  onAdd,
  limit,
}: {
  fields: RequiredField[];
  onChange: (fields: RequiredField[]) => void;
  onUpdate: (index: number, patch: Partial<RequiredField>) => void;
  onAdd: () => void;
  limit: number;
}) {
  return (
    <div>
      <label className="text-[12px] font-bold uppercase tracking-wide text-muted">
        Какие данные нужно узнать
      </label>
      <div className="mt-1 space-y-3">
        {fields.map((field, index) => (
          <div key={index} className="space-y-2 rounded-xl border border-line p-3">
            <div className="flex gap-2">
              <input
                value={field.label}
                onChange={(e) => onUpdate(index, { label: e.target.value })}
                placeholder="Название, например «Бюджет»"
                className={input("flex-1")}
              />
              <select
                value={field.scope}
                onChange={(e) =>
                  onUpdate(index, { scope: e.target.value as RequiredField["scope"] })
                }
                className={input()}
              >
                {Object.entries(SCOPE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                aria-label="Удалить поле"
                onClick={() => onChange(fields.filter((_, i) => i !== index))}
                className="rounded-lg border border-line px-2 text-muted hover:bg-hovered"
              >
                <Trash2 size={14} />
              </button>
            </div>
            <textarea
              rows={1}
              value={field.question}
              onChange={(e) => onUpdate(index, { question: e.target.value })}
              placeholder="Текст вопроса клиенту"
              className={input("w-full")}
            />
            <div className="flex flex-wrap items-center gap-3 text-[12px] text-muted">
              <label className="flex items-center gap-1.5">
                Приоритет
                <input
                  type="number"
                  min={1}
                  max={1000}
                  value={field.priority}
                  onChange={(e) => onUpdate(index, { priority: Number(e.target.value) })}
                  className={input("w-16")}
                />
              </label>
              {/* The key names the stored fact and must stay stable when the
                  wording changes, so it stays editable -- but as the technical
                  detail it is, not as the field's name. */}
              <label className="flex items-center gap-1.5" title="Служебный ключ факта">
                Ключ
                <input
                  value={field.key}
                  onChange={(e) => onUpdate(index, { key: e.target.value })}
                  placeholder="budget"
                  className={input("w-36 font-mono")}
                />
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={field.askable}
                  onChange={(e) => onUpdate(index, { askable: e.target.checked })}
                />
                Можно спросить
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={field.accept_inferred}
                  onChange={(e) => onUpdate(index, { accept_inferred: e.target.checked })}
                />
                Достаточно догадки ИИ
              </label>
              {field.accept_inferred && (
                <label className="flex items-center gap-1.5">
                  Уверенность от
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    value={field.min_confidence}
                    onChange={(e) => onUpdate(index, { min_confidence: Number(e.target.value) })}
                    className={input("w-16")}
                  />
                </label>
              )}
            </div>
          </div>
        ))}
      </div>
      {fields.length < limit && (
        <button
          type="button"
          onClick={onAdd}
          className="mt-2 inline-flex items-center gap-1 text-[12px] font-semibold text-accent hover:underline"
        >
          <Plus size={13} /> Добавить поле
        </button>
      )}
    </div>
  );
}

function Scenarios({
  rules,
  onChange,
  onUpdate,
  onAdd,
  vocabulary,
  safetyTriggers,
  siblingStageNames,
  limit,
}: {
  rules: ScenarioRule[];
  onChange: (rules: ScenarioRule[]) => void;
  onUpdate: (index: number, patch: Partial<ScenarioRule>) => void;
  onAdd: () => void;
  vocabulary: StageVocabulary;
  safetyTriggers: Set<string>;
  siblingStageNames: string[];
  limit: number;
}) {
  return (
    <div>
      <label className="text-[12px] font-bold uppercase tracking-wide text-muted">
        Сценарии (реакция на событие)
      </label>
      <div className="mt-1 space-y-3">
        {rules.map((rule, index) => {
          const isSafety = safetyTriggers.has(rule.trigger);
          const availableActions = isSafety
            ? vocabulary.actions.filter((item) => SAFETY_ACTIONS.includes(item.value as never))
            : vocabulary.actions;
          return (
            <div key={index} className="space-y-2 rounded-xl border border-line p-3">
              <div className="flex flex-wrap gap-2">
                <input
                  list="stage-agent-triggers"
                  value={rule.trigger}
                  onChange={(e) => updateTriggerAndAction(e.target.value)}
                  placeholder="событие (например price_requested)"
                  className={input("flex-1")}
                />
                <select
                  value={rule.action}
                  onChange={(e) =>
                    onUpdate(index, {
                      action: e.target.value as ScenarioRule["action"],
                      template: e.target.value === "send_template" ? rule.template : null,
                    })
                  }
                  className={input()}
                >
                  {availableActions.map((item) => (
                    <option key={item.value} value={item.value}>
                      {ACTION_LABELS[item.value] ?? item.value}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  aria-label="Удалить сценарий"
                  onClick={() => onChange(rules.filter((_, i) => i !== index))}
                  className="rounded-lg border border-line px-2 text-muted hover:bg-hovered"
                >
                  <Trash2 size={14} />
                </button>
              </div>
              {isSafety && (
                <p className="text-[11px] text-warn">
                  Это событие означает отказ клиента — доступны только действия, останавливающие
                  диалог.
                </p>
              )}
              {rule.action === "send_template" && (
                <input
                  value={rule.template ?? ""}
                  onChange={(e) => onUpdate(index, { template: e.target.value })}
                  placeholder="Имя шаблона сообщений"
                  className={input("w-full")}
                />
              )}
              {(rule.action === "reply_stop" || rule.action === "handoff") && (
                <textarea
                  rows={1}
                  value={rule.instruction}
                  onChange={(e) => onUpdate(index, { instruction: e.target.value })}
                  placeholder="Что написать клиенту перед остановкой (необязательно)"
                  className={input("w-full")}
                />
              )}
              {!SAFETY_ACTIONS.includes(rule.action as never) && (
                <select
                  value={rule.target_stage ?? ""}
                  onChange={(e) => onUpdate(index, { target_stage: e.target.value || null })}
                  className={input("w-full")}
                >
                  <option value="">Не переводить на другой этап</option>
                  {siblingStageNames.map((name) => (
                    <option key={name} value={name}>
                      Перевести на «{name}»
                    </option>
                  ))}
                </select>
              )}
            </div>
          );

          function updateTriggerAndAction(trigger: string) {
            const nowSafety = safetyTriggers.has(trigger);
            onUpdate(index, {
              trigger,
              action: nowSafety && !SAFETY_ACTIONS.includes(rule.action as never)
                ? "stop"
                : rule.action,
            });
          }
        })}
      </div>
      <datalist id="stage-agent-triggers">
        {vocabulary.triggers.map((item) => (
          <option key={item.value} value={item.value} />
        ))}
      </datalist>
      {rules.length < limit && (
        <button
          type="button"
          onClick={onAdd}
          className="mt-2 inline-flex items-center gap-1 text-[12px] font-semibold text-accent hover:underline"
        >
          <Plus size={13} /> Добавить сценарий
        </button>
      )}
    </div>
  );
}

function Transition({
  value,
  onChange,
  onComplete,
  siblingStageNames,
}: {
  value: StageAgentConfig["transition"];
  onChange: (value: StageAgentConfig["transition"]) => void;
  onComplete: Array<"next" | "stay" | "manual">;
  siblingStageNames: string[];
}) {
  const labels: Record<string, string> = {
    next: "перевести на следующий этап",
    stay: "оставить на этом этапе",
    manual: "решает человек",
  };
  return (
    <div>
      <label className="text-[12px] font-bold uppercase tracking-wide text-muted">
        Когда все данные собраны
      </label>
      <div className="mt-1 flex flex-wrap gap-2">
        <select
          value={value.on_complete}
          onChange={(e) =>
            onChange({ ...value, on_complete: e.target.value as typeof value.on_complete })
          }
          className={input()}
        >
          {onComplete.map((item) => (
            <option key={item} value={item}>
              {labels[item] ?? item}
            </option>
          ))}
        </select>
        {value.on_complete !== "stay" && (
          <select
            value={value.target_stage ?? ""}
            onChange={(e) => onChange({ ...value, target_stage: e.target.value || null })}
            className={input()}
          >
            <option value="">По порядку этапов</option>
            {siblingStageNames.map((name) => (
              <option key={name} value={name}>
                Конкретно: «{name}»
              </option>
            ))}
          </select>
        )}
      </div>
      <div className="mt-2 flex flex-wrap gap-4 text-[12px] text-muted">
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={value.require_all_fields}
            onChange={(e) => onChange({ ...value, require_all_fields: e.target.checked })}
          />
          Только когда собраны все обязательные данные
        </label>
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={value.require_confirmation}
            onChange={(e) => onChange({ ...value, require_confirmation: e.target.checked })}
          />
          Подтверждение человека перед переводом
        </label>
      </div>
    </div>
  );
}

function Touch({
  value,
  onChange,
}: {
  value: StageAgentConfig["touch"];
  onChange: (value: StageAgentConfig["touch"]) => void;
}) {
  return (
    <div>
      <label className="text-[12px] font-bold uppercase tracking-wide text-muted">
        Если клиент не отвечает
      </label>
      <div className="mt-1 flex flex-wrap items-center gap-3 text-[13px]">
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={value.enabled}
            onChange={(e) => onChange({ ...value, enabled: e.target.checked })}
          />
          Напоминать первым
        </label>
        {value.enabled && (
          <>
            <label className="flex items-center gap-1.5 text-muted">
              первое касание через
              <input
                type="number"
                min={0}
                value={value.initial_delay_minutes ?? 0}
                onChange={(e) =>
                  onChange({ ...value, initial_delay_minutes: Math.max(0, Number(e.target.value)) })
                }
                className={input("w-16")}
              />
              мин
            </label>
            <label className="flex items-center gap-1.5 text-muted">
              через
              <input
                type="number"
                min={1}
                value={value.delay_hours}
                onChange={(e) => onChange({ ...value, delay_hours: Number(e.target.value) })}
                className={input("w-16")}
              />
              ч
            </label>
            <label className="flex items-center gap-1.5 text-muted">
              повторы, дни
              <input
                value={(value.sequence_days ?? []).join(", ")}
                onChange={(e) =>
                  onChange({
                    ...value,
                    sequence_days: e.target.value
                      .split(",")
                      .map((item) => Number(item.trim()))
                      .filter((item) => Number.isInteger(item) && item > 0),
                  })
                }
                placeholder="1, 3, 7, 14"
                className={input("w-32")}
              />
            </label>
            <label className="flex items-center gap-1.5 text-muted">
              максимум
              <input
                type="number"
                min={0}
                max={20}
                value={value.max_touches}
                onChange={(e) => onChange({ ...value, max_touches: Number(e.target.value) })}
                className={input("w-16")}
              />
              раз
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={value.quiet_hours !== null}
                onChange={(e) =>
                  onChange({ ...value, quiet_hours: e.target.checked ? [22, 9] : null })
                }
              />
              Не писать ночью
            </label>
            {value.quiet_hours && (
              <span className="flex items-center gap-1.5 text-muted">
                с
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={value.quiet_hours[0]}
                  onChange={(e) =>
                    onChange({
                      ...value,
                      quiet_hours: [Number(e.target.value), value.quiet_hours![1]],
                    })
                  }
                  className={input("w-14")}
                />
                до
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={value.quiet_hours[1]}
                  onChange={(e) =>
                    onChange({
                      ...value,
                      quiet_hours: [value.quiet_hours![0], Number(e.target.value)],
                    })
                  }
                  className={input("w-14")}
                />
              </span>
            )}
          </>
        )}
      </div>
    </div>
  );
}
