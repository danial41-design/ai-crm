"use client";

import { Bot, Loader2, Plus, Save, Trash2, Workflow } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { Pipeline, Stage, StageAgentConfig, StageVocabulary, Transition } from "@/lib/contracts";
import { StageAgentEditorModal } from "./stage-agent-editor";

export function PipelineSettings() {
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [pipelineId, setPipelineId] = useState("");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [vocabulary, setVocabulary] = useState<StageVocabulary | null>(null);
  const [editingStage, setEditingStage] = useState<Stage | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        setVocabulary(await api<StageVocabulary>("/pipelines/agent-config/vocabulary"));
      } catch {
        // The stage list and FSM editor still work without it; only the AI
        // settings button is unavailable until this loads.
      }
    })();
  }, []);

  const load = useCallback(async () => {
    const rows = (await api<Pipeline[]>("/pipelines")).filter(
      (pipeline) => pipeline.entity_type === "lead",
    );
    setPipelines(rows);
    setPipelineId((current) => current || rows[0]?.id || "");
    setLoaded(true);
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        await load();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Воронки загрузить не удалось.");
        setLoaded(true);
      }
    })();
  }, [load]);

  const pipeline = pipelines.find((item) => item.id === pipelineId);
  const stages = [...(pipeline?.stages ?? [])].sort((a, b) => a.position - b.position);

  async function createPipeline(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const name = String(form.get("name") ?? "").trim();
    if (!name || busy) return;
    setBusy(true);
    setError("");
    try {
      const created = await api<Pipeline>("/pipelines", {
        method: "POST",
        body: JSON.stringify({
          name,
          entity_type: "lead",
          settings: { is_default: pipelines.length === 0 },
          stages: [
            { name: "Новый", position: 0, probability: 5, type: "OPEN", settings: {} },
            { name: "В работе", position: 1, probability: 30, type: "OPEN", settings: {} },
          ],
        }),
      });
      event.currentTarget.reset();
      await load();
      setPipelineId(created.id);
      const ordered = [...created.stages].sort((a, b) => a.position - b.position);
      if (ordered.length === 2) {
        await createTransition(created.id, ordered[0].id, ordered[1].id);
        await createTransition(created.id, ordered[1].id, ordered[0].id);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Создать воронку не удалось.");
    } finally {
      setBusy(false);
    }
  }

  async function createTransition(targetPipelineId: string, sourceId: string, targetId: string) {
    return api<Transition>(`/pipelines/${targetPipelineId}/transitions`, {
      method: "POST",
      body: JSON.stringify({ source_stage_id: sourceId, target_stage_id: targetId, enabled: true }),
    });
  }

  async function addStage(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pipeline || busy) return;
    const name = String(new FormData(event.currentTarget).get("name") ?? "").trim();
    if (!name) return;
    setBusy(true);
    setError("");
    try {
      const previous = stages.at(-1);
      const created = await api<Stage>(`/pipelines/${pipeline.id}/stages`, {
        method: "POST",
        body: JSON.stringify({
          name,
          position: previous ? previous.position + 1 : 0,
          probability: previous ? Math.min(previous.probability + 20, 100) : 0,
          type: "OPEN",
          settings: {},
        }),
      });
      if (previous) {
        await createTransition(pipeline.id, previous.id, created.id);
        await createTransition(pipeline.id, created.id, previous.id);
      }
      event.currentTarget.reset();
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Добавить этап не удалось.");
    } finally {
      setBusy(false);
    }
  }

  async function saveStage(event: React.FormEvent<HTMLFormElement>, stage: Stage) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const intervalDays = Number(form.get("touch_interval_days") ?? 1);
      if (!Number.isInteger(intervalDays) || intervalDays < 1 || intervalDays > 99) {
        setError("Интервал касаний должен быть целым числом от 1 до 99 дней.");
        return;
      }
      const currentAi = stage.settings?.ai as StageAgentConfig | undefined;
      const ai = currentAi ?? vocabulary?.defaults;
      await api(`/pipelines/stages/${stage.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: String(form.get("name") ?? "").trim(),
          type: String(form.get("type") ?? "OPEN"),
          settings: ai ? {
            ...stage.settings,
            ai: { ...ai, touch: { ...ai.touch, delay_hours: intervalDays * 24, sequence_days: [] } },
          } : stage.settings,
          reason: "Updated in funnel editor",
        }),
      });
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сохранить этап не удалось.");
    } finally {
      setBusy(false);
    }
  }

  async function markDefault() {
    if (!pipeline) return;
    setBusy(true);
    try {
      await api(`/pipelines/${pipeline.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          settings: { ...(pipeline.settings ?? {}), is_default: true },
          reason: "Selected as default inbound funnel",
        }),
      });
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Назначить воронку не удалось.");
    } finally {
      setBusy(false);
    }
  }

  async function removeStage(stage: Stage) {
    if (!window.confirm(`Удалить пустой этап «${stage.name}»?`)) return;
    setBusy(true);
    try {
      await api(`/pipelines/stages/${stage.id}`, {
        method: "DELETE",
        body: JSON.stringify({ reason: "Deleted in funnel editor" }),
      });
      await load();
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Этап с карточками удалить нельзя — сначала переместите клиентов.",
      );
    } finally {
      setBusy(false);
    }
  }

  function stageAgentSummary(stage: Stage): string {
    const config = stage.settings?.ai as StageAgentConfig | undefined;
    if (!config) return "ИИ выключен на этом этапе";
    const enabled = [config.ai_enabled && "автоответы", config.touch.enabled && "плановые касания"].filter(Boolean);
    if (!enabled.length) return "ИИ выключен на этом этапе";
    return config.goal ? `${enabled.join(" + ")} · цель: ${config.goal}` : `${enabled.join(" + ")} · цель не задана`;
  }

  function touchIntervalDays(stage: Stage): number {
    const config = stage.settings?.ai as StageAgentConfig | undefined;
    return Math.min(99, Math.max(1, Math.round((config?.touch.delay_hours ?? 24) / 24)));
  }

  if (!loaded) {
    return <Panel className="flex min-h-40 items-center justify-center gap-2 text-sm text-muted"><Loader2 className="animate-spin" size={18} />Загружаем воронки…</Panel>;
  }

  return (
    <div className="space-y-4">
      {error && <p className="rounded-xl border border-danger-border bg-danger-soft p-3 text-sm text-danger">{error}</p>}
      <Panel className="p-5">
        <div className="flex flex-wrap items-center gap-3">
          <Workflow size={18} className="text-muted" />
          <select
            value={pipelineId}
            onChange={(event) => setPipelineId(event.target.value)}
            className="rounded-xl border border-line bg-subtle px-3 py-2 text-sm"
          >
            <option value="">Нет воронки</option>
            {pipelines.map((item) => <option key={item.id} value={item.id}>{item.name}{item.settings?.is_default ? " · default" : ""}</option>)}
          </select>
          {pipeline && !pipeline.settings?.is_default && <button type="button" onClick={() => void markDefault()} className="rounded-xl border border-line px-3 py-2 text-xs font-semibold hover:bg-hovered">Принимать новые WAHA-лиды сюда</button>}
          <form onSubmit={createPipeline} className="ml-auto flex gap-2">
            <input name="name" required placeholder="Новая воронка" className="rounded-xl border border-line bg-subtle px-3 py-2 text-sm" />
            <button disabled={busy} className="rounded-xl bg-solid px-3 text-solid-fg"><Plus size={16} /></button>
          </form>
        </div>
      </Panel>

      {pipeline && (
        <>
          <Panel className="p-5">
            <h2 className="text-[15px] font-bold text-heading">Этапы и касания</h2>
            <div className="mt-4 space-y-2">
              {stages.map((stage) => (
                <div key={stage.id} className="space-y-2 rounded-xl border border-line p-3">
                  <form onSubmit={(event) => void saveStage(event, stage)} className="grid gap-2 sm:grid-cols-[1fr_100px_120px_auto_auto]">
                    <input name="name" defaultValue={stage.name} required className="rounded-lg border border-line bg-subtle px-2 py-1.5 text-sm" />
                    <label className="relative">
                      <span className="sr-only">Интервал касаний, дни</span>
                      <input name="touch_interval_days" type="number" min="1" max="99" defaultValue={touchIntervalDays(stage)} title="Интервал плановых касаний в днях" className="w-full rounded-lg border border-line bg-subtle px-2 py-1.5 pr-9 text-sm" />
                      <span className="pointer-events-none absolute inset-y-0 right-2 flex items-center text-xs text-muted">дн.</span>
                    </label>
                    <select name="type" defaultValue={stage.type} className="rounded-lg border border-line bg-subtle px-2 py-1.5 text-sm"><option value="OPEN">В работе</option><option value="WON">Успех</option><option value="LOST">Потеря</option></select>
                    <button disabled={busy} aria-label={`Сохранить ${stage.name}`} className="rounded-lg border border-line p-2 hover:bg-hovered"><Save size={15} /></button>
                    <button type="button" disabled={busy || stages.length === 1} aria-label={`Удалить ${stage.name}`} onClick={() => void removeStage(stage)} className="rounded-lg border border-danger-border p-2 text-danger hover:bg-danger-soft"><Trash2 size={15} /></button>
                  </form>
                  <div className="flex items-center justify-between gap-2 border-t border-line pt-2">
                    <p className="truncate text-[12px] text-muted">{stageAgentSummary(stage)}</p>
                    <button
                      type="button"
                      disabled={!vocabulary}
                      onClick={() => setEditingStage(stage)}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-[12px] font-semibold hover:bg-hovered disabled:opacity-60"
                    >
                      <Bot size={13} /> Настройки ИИ
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <form onSubmit={addStage} className="mt-3 flex max-w-md gap-2"><input name="name" required placeholder="Название нового этапа" className="min-w-0 flex-1 rounded-xl border border-line bg-subtle px-3 py-2 text-sm" /><button disabled={busy} className="rounded-xl border border-line px-3 text-sm font-semibold hover:bg-hovered">Добавить этап</button></form>
          </Panel>
        </>
      )}

      {editingStage && vocabulary && (
        <StageAgentEditorModal
          stage={editingStage}
          siblingStageNames={stages.filter((item) => item.id !== editingStage.id).map((item) => item.name)}
          vocabulary={vocabulary}
          onClose={() => setEditingStage(null)}
          onSaved={() => {
            setEditingStage(null);
            void load();
          }}
        />
      )}
    </div>
  );
}
