"use client";

import { ArrowRight, Check, LoaderCircle, Pencil, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Logo } from "@/components/landing/Logo";
import { api } from "@/lib/api";

type Issue = { code: string; message: string; path: string };
type Stage = { name: string; probability: number; ai?: { goal?: string; ai_enabled?: boolean } };
type Preview = {
  status: "confirmation_required" | "invalid";
  blueprint: { pipeline_name: string; stages: Stage[]; custom_fields: Array<{ name: string }>; automations: Array<{ name: string }> };
  provider: string; warning?: string; validation: { errors: Issue[]; warnings: Issue[] };
  pending_action_id: string | null; expected_version?: number;
};

const sourceOptions = ["WhatsApp", "Instagram", "Сайт", "2GIS", "Реклама", "Рекомендации", "Холодная база", "Звонки", "Другое"];
const actionOptions = ["Менеджер пишет первым", "Клиент пишет нам первым", "Звоним клиенту", "Отправляем предложение / прайс", "Записываем на встречу", "Другое"];
const processingLabels = ["Определяем путь клиента", "Создаём этапы воронки", "Настраиваем первое касание", "Подготавливаем follow-up", "Формируем правила AI"];
const defaultStages = ["Новый", "Контакт установлен", "Есть интерес", "Предложение отправлено", "Клиент"];
const basicDescription = "Создайте базовую универсальную воронку для новых клиентов, первого контакта, предложения и успешной сделки.";

function ChoiceCards({ options, selected, onToggle, label }: { options: string[]; selected: string[]; onToggle: (value: string) => void; label: string }) {
  return <div className="onboarding-choices" role="group" aria-label={label}>{options.map((option) => {
    const active = selected.includes(option);
    return <button key={option} type="button" className={active ? "is-selected" : ""} aria-pressed={active} onClick={() => onToggle(option)}>{active && <Check size={14}/>} {option}</button>;
  })}</div>;
}

export default function OnboardingPage() {
  const router = useRouter();
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const [sources, setSources] = useState<string[]>([]); const [actions, setActions] = useState<string[]>([]);
  const [product, setProduct] = useState(""); const [salesFlow, setSalesFlow] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null); const [error, setError] = useState("");
  const [operation, setOperation] = useState<"idle" | "generating" | "applying" | "editing" | "skipping">("idle");
  const [processingStep, setProcessingStep] = useState(0);

  useEffect(() => {
    const task = window.setTimeout(() => { const draft = sessionStorage.getItem("onboarding_draft"); if (draft) setProduct(draft); sessionStorage.removeItem("onboarding_draft"); }, 0);
    return () => { window.clearTimeout(task); if (timer.current) clearInterval(timer.current); };
  }, []);
  const description = useMemo(() => [sources.length ? `Источники клиентов: ${sources.join(", ")}.` : "", actions.length ? `После обращения: ${actions.join(", ")}.` : "", product.trim() ? `Компания и предложение: ${product.trim()}` : "", salesFlow.trim() ? `Процесс продажи: ${salesFlow.trim()}` : ""].filter(Boolean).join("\n"), [sources, actions, product, salesFlow]);
  const busy = operation !== "idle";
  const toggle = (setter: React.Dispatch<React.SetStateAction<string[]>>) => (value: string) => setter((current) => current.includes(value) ? current.filter((item) => item !== value) : [...current, value]);

  async function requestPreview(payload: string) {
    return api<Preview>("/onboarding/preview", { method: "POST", body: JSON.stringify({ description: payload }) });
  }
  async function apply(result: Preview) {
    if (!result.pending_action_id) throw new Error("Предварительная настройка не готова к применению.");
    await api(`/onboarding/${result.pending_action_id}/apply`, { method: "POST", body: JSON.stringify({ expected_version: result.expected_version }) });
  }
  async function generatePreview() {
    if (busy) return;
    if (product.trim().length < 12) { setError("Коротко расскажите, что продаёт компания."); document.getElementById("product")?.focus(); return; }
    setError(""); setOperation("generating"); setProcessingStep(0);
    timer.current = setInterval(() => setProcessingStep((current) => Math.min(current + 1, processingLabels.length - 1)), 650);
    try { setPreview(await requestPreview(description)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось подготовить настройки."); }
    finally { if (timer.current) clearInterval(timer.current); timer.current = null; setProcessingStep(processingLabels.length); setOperation("idle"); }
  }
  async function applyPreview() {
    if (!preview || busy) return; setOperation("applying"); setError("");
    try { await apply(preview); router.push("/clients"); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось применить настройки."); setOperation("idle"); }
  }
  async function editPreview() {
    if (!preview || busy) return; setOperation("editing"); setError("");
    try { if (preview.pending_action_id && preview.expected_version !== undefined) await api(`/pending-actions/${preview.pending_action_id}/decision`, { method: "POST", body: JSON.stringify({ decision: "CANCEL", expected_version: preview.expected_version }) }); setPreview(null); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось вернуться к редактированию."); }
    finally { setOperation("idle"); }
  }
  async function skip() {
    if (busy) return; setOperation("skipping"); setError("");
    try {
      if (preview?.pending_action_id && preview.expected_version !== undefined) await api(`/pending-actions/${preview.pending_action_id}/decision`, { method: "POST", body: JSON.stringify({ decision: "CANCEL", expected_version: preview.expected_version }) });
      const basic = await requestPreview(basicDescription); await apply(basic); router.push("/clients");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось создать базовую конфигурацию."); setOperation("idle"); }
  }

  const stages = preview?.blueprint.stages.map((stage) => stage.name) ?? defaultStages;
  return <main className="auth-flow onboarding-page"><div className="onboarding-shell auth-page-enter">
    <header className="onboarding-top"><Link href="/" className="auth-logo" aria-label="IFlowCRM — на главную"><Logo size={34}/></Link><div className="onboarding-final"><span>Финальный шаг</span><i/><i/><i className="is-active"/></div></header>
    <div className="onboarding-intro"><p className="auth-eyebrow">Настройка AI</p><h1>Настроим IFlowCRM<br/> под ваш бизнес</h1><p>Расскажите, как вы привлекаете и обрабатываете клиентов. AI предложит воронку и сценарии работы.</p></div>
    <div className="onboarding-grid">
      <section className="onboarding-questions" aria-label="Вопросы о бизнесе">
        <div className="onboarding-question"><span className="question-number">01</span><h2>Откуда приходят ваши клиенты?</h2><p>Выберите все подходящие варианты.</p><ChoiceCards options={sourceOptions} selected={sources} onToggle={toggle(setSources)} label="Источники клиентов"/></div>
        <div className="onboarding-question"><span className="question-number">02</span><h2>Что происходит после появления клиента?</h2><p>Можно выбрать несколько сценариев.</p><ChoiceCards options={actionOptions} selected={actions} onToggle={toggle(setActions)} label="Первое действие с клиентом"/></div>
        <div className="onboarding-question"><span className="question-number">03</span><label htmlFor="product">Что вы продаёте?</label><textarea id="product" value={product} onChange={(event) => setProduct(event.target.value)} placeholder="Например: Мы стоматология в Астане. Занимаемся имплантацией, лечением и протезированием…"/><p>Можно написать обычными словами — AI сам структурирует информацию.</p></div>
        <div className="onboarding-question"><span className="question-number">04</span><label htmlFor="sales-flow">Как выглядит ваша продажа? <small>Необязательно</small></label><textarea id="sales-flow" className="is-compact" value={salesFlow} onChange={(event) => setSalesFlow(event.target.value)} placeholder="Новый клиент → связались → выявили потребность → предложение → клиент"/><button type="button" className="onboarding-ai-suggest" onClick={() => setSalesFlow("AI предложит оптимальный процесс на основе описания бизнеса")}>✨ AI предложит сам</button></div>
        <div className="onboarding-error" role="alert">{error}</div>
        <button type="button" className="auth-primary onboarding-generate" disabled={busy || !!preview} onClick={generatePreview}>{operation === "generating" ? <><LoaderCircle className="auth-spin" size={18}/> IFlowCRM анализирует бизнес...</> : <><Sparkles size={18}/> Настроить CRM с AI</>}</button>
        <button type="button" className="onboarding-skip" disabled={busy} onClick={skip}>{operation === "skipping" ? "Создаём базовую CRM..." : "Настроить позже"}</button>
      </section>
      <aside className="onboarding-preview" aria-live="polite">
        <div className="preview-heading"><span>IFlowCRM предлагает</span><strong>{preview ? "Предлагаемая структура CRM" : "Будущая структура CRM"}</strong></div>
        {operation === "generating" ? <div className="processing-state"><div className="processing-orb"><Sparkles size={24}/></div><h2>IFlowCRM анализирует ваш бизнес...</h2>{processingLabels.map((label, index) => <p key={label} className={index < processingStep ? "is-done" : index === processingStep ? "is-current" : ""}>{index < processingStep ? <Check size={15}/> : index === processingStep ? <LoaderCircle className="auth-spin" size={15}/> : <span/>}{label}</p>)}</div> : <>
          <div className="preview-card"><div className="preview-card__title"><span>Воронка продаж</span><small>{preview ? "Готово к подтверждению" : "Предпросмотр"}</small></div><div className="preview-pipeline">{stages.map((stage, index) => <div key={`${stage}-${index}`}><span>{String(index + 1).padStart(2, "0")}</span><b>{stage}</b>{index < stages.length - 1 && <i/>}</div>)}</div></div>
          <div className="preview-card"><div className="preview-card__title"><span>AI будет</span></div><ul><li><Check size={14}/> писать новым клиентам первым</li><li><Check size={14}/> отвечать на сообщения</li><li><Check size={14}/> делать повторные касания</li><li><Check size={14}/> определять интерес</li><li><Check size={14}/> передавать сложные обращения менеджеру</li></ul></div>
          <div className="preview-card preview-sources"><div className="preview-card__title"><span>Источники</span></div><div>{(sources.length ? sources : ["WhatsApp", "Instagram", "Сайт", "Реклама"]).map((source) => <span key={source}>{source}</span>)}</div></div>
          {preview?.status === "invalid" && <div className="preview-invalid">Настройки требуют уточнения.{preview.validation.errors.map((issue) => <p key={issue.code + issue.path}>{issue.message}</p>)}</div>}
          {preview?.validation.warnings.map((issue) => <p className="preview-warning" key={issue.code + issue.path}>{issue.message}</p>)}
          {preview?.status === "confirmation_required" && <div className="preview-actions"><button type="button" className="preview-edit" disabled={busy} onClick={editPreview}><Pencil size={16}/> Изменить</button><button type="button" className="auth-primary" disabled={busy} onClick={applyPreview}>{operation === "applying" ? <><LoaderCircle className="auth-spin" size={17}/> Применяем...</> : <>Применить настройки <ArrowRight size={17}/></>}</button></div>}
        </>}
        {!preview && operation === "idle" && <p className="preview-hint">Выбирайте источники и описывайте процесс — справа появятся контекстные подсказки. Полный запрос к AI отправится только по кнопке.</p>}
      </aside>
    </div>
  </div></main>;
}
