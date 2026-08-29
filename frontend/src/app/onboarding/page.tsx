"use client";

import { ArrowRight, Check, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

type Issue = { code: string; message: string; path: string };
type Preview = {
  status: "confirmation_required" | "invalid";
  blueprint: {
    pipeline_name: string;
    stages: Array<{ name: string; probability: number; goal?: string; ai_enabled?: boolean }>;
    custom_fields: Array<{ name: string }>;
    automations: Array<{ name: string }>;
  };
  provider: string;
  warning?: string;
  validation: { errors: Issue[]; warnings: Issue[] };
  pending_action_id: string | null;
  expected_version?: number;
};

const templates = [
  ["Sales agency", "Мы B2B sales agency. Лиды приходят с сайта и рекомендаций, проходят квалификацию, встречу, коммерческое предложение и переговоры."],
  ["Real estate", "Агентство недвижимости получает заявки с порталов, квалифицирует бюджет, проводит показы, согласует условия и закрывает сделку."],
  ["Consulting", "Консалтинговая компания принимает входящие запросы, проводит discovery, готовит предложение, согласует договор и запускает проект."],
  ["Beauty", "Студия красоты получает записи из социальных сетей, подтверждает визит, оказывает услугу и планирует повторное посещение."],
  ["Services", "Сервисная компания принимает заявки, уточняет задачу, оценивает стоимость, выполняет работу и получает оплату."],
  ["E-commerce", "Интернет-магазин получает заказы, подтверждает наличие, принимает оплату, передаёт в доставку и контролирует получение."],
] as const;

export default function Page() {
  const router = useRouter();
  const [description, setDescription] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => { const draft = sessionStorage.getItem("onboarding_draft"); if (!draft) return; const timer = window.setTimeout(() => setDescription(draft), 0); sessionStorage.removeItem("onboarding_draft"); return () => window.clearTimeout(timer); }, []);

  async function createBlueprint() {
    if (description.trim().length < 20) {
      setError("Опишите бизнес хотя бы в нескольких предложениях.");
      return;
    }
    setLoading(true); setError("");
    try {
      setPreview(await api<Preview>("/onboarding/preview", {
        method: "POST",
        body: JSON.stringify({ description }),
      }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось создать blueprint.");
    } finally {
      setLoading(false);
    }
  }

  async function applyBlueprint() {
    // A blueprint that failed validation has no confirmable action behind it.
    if (!preview?.pending_action_id) return;
    setLoading(true); setError("");
    try {
      await api(`/onboarding/${preview.pending_action_id}/apply`, {
        method: "POST",
        body: JSON.stringify({ expected_version: preview.expected_version }),
      });
      router.push("/clients");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось применить blueprint.");
    } finally {
      setLoading(false);
    }
  }

  async function cancelBlueprint() {
    if (!preview?.pending_action_id || preview.expected_version === undefined) { setPreview(null); return; }
    setLoading(true); setError("");
    try {
      await api(`/pending-actions/${preview.pending_action_id}/decision`, { method: "POST", body: JSON.stringify({ decision: "CANCEL", expected_version: preview.expected_version }) });
      setPreview(null);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось отменить preview."); }
    finally { setLoading(false); }
  }

  return <main className="grid-bg min-h-screen p-6"><div className="mx-auto max-w-5xl py-16"><Link href="/" className="font-black">onAIcode</Link><p className="mt-16 text-sm font-bold text-black/40">AI ONBOARDING</p><h1 className="mt-2 max-w-3xl text-6xl font-black tracking-tight">Как работает ваш бизнес?</h1><p className="mt-5 max-w-2xl text-lg text-black/55">Опишите источники лидов, этапы продаж и follow-up. Сначала будет preview — никаких изменений без Apply.</p><div className="mt-6 flex flex-wrap gap-2">{templates.map(([name,text])=><button key={name} onClick={()=>setDescription(text)} className="rounded-full border bg-white px-3 py-2 text-sm hover:bg-lime">{name}</button>)}<button onClick={()=>setDescription("")} className="rounded-full border bg-white px-3 py-2 text-sm hover:bg-lime">Custom</button></div><div className="card mt-6 grid gap-5 p-6 lg:grid-cols-2"><div><textarea value={description} onChange={(event) => setDescription(event.target.value)} className="input min-h-64 resize-none" placeholder="Лиды приходят…"/><button disabled={loading} onClick={createBlueprint} className="btn btn-accent mt-4 w-full"><Sparkles size={18}/>{loading ? "Создаю…" : "Создать blueprint"}</button>{error && <p className="mt-3 rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}</div><div className="rounded-2xl bg-fog p-5"><b>Live Preview</b>{preview ? <div className="mt-5"><h2 className="text-xl font-black">{preview.blueprint.pipeline_name}</h2><div className="mt-4 flex flex-wrap gap-2">{preview.blueprint.stages.map((stage) => <span key={stage.name} className="rounded-full bg-white px-3 py-2 text-sm">{stage.name} · {stage.probability}%</span>)}</div><div className="mt-3 space-y-1.5">{preview.blueprint.stages.map((stage) => stage.ai_enabled === false ? null : <p key={stage.name} className="text-xs text-black/60"><b>{stage.name}:</b> {stage.goal || "цель не задана"}</p>)}</div><p className="mt-5 text-sm text-black/50">{preview.blueprint.custom_fields.length} полей · {preview.blueprint.automations.length} автоматизаций · {preview.provider}</p>{preview.warning && <p className="mt-3 text-xs text-amber-700">Provider fallback: {preview.warning}</p>}{preview.validation.warnings.map((issue) => <p key={issue.code + issue.path} className="mt-2 text-xs text-amber-700">{issue.message}</p>)}{preview.status === "invalid" ? <div className="mt-6 rounded-xl bg-red-50 p-3"><b className="text-sm text-red-700">Blueprint нельзя применить:</b>{preview.validation.errors.map((issue) => <p key={issue.code + issue.path} className="mt-1 text-sm text-red-700">{issue.message}</p>)}</div> : <div className="mt-6 flex gap-2"><button disabled={loading} onClick={cancelBlueprint} className="btn flex-1 border bg-white">Отменить</button><button disabled={loading} onClick={applyBlueprint} className="btn btn-primary flex-1"><Check size={18}/>Apply</button></div>}</div> : <p className="mt-10 text-center text-sm text-black/40">{description ? "Описание готово к backend validation." : "Выберите шаблон или начните описание слева"}</p>}</div></div><Link href="/clients" className="btn btn-primary mt-6">Пропустить <ArrowRight size={18}/></Link></div></main>;
}
