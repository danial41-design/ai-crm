"use client";

import { motion } from "framer-motion";
import { ArrowRight, Bot, Check, Sparkles, Workflow } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { getToken } from "@/lib/api";

export default function Landing() {
  const router = useRouter();
  const [leads, setLeads] = useState(240);
  const [deal, setDeal] = useState(1800);
  const [loss, setLoss] = useState(14);
  const missed = useMemo(() => Math.round(leads * deal * loss / 100), [leads, deal, loss]);
  const [prompt, setPrompt] = useState("У нас B2B-агентство. Лиды приходят с сайта, после встречи отправляем КП.");

  useEffect(() => {
    if (getToken()) {
      router.replace("/clients");
    }
  }, [router]);

  function startOnboarding() {
    sessionStorage.setItem("onboarding_draft", prompt);
    router.push(getToken() ? "/onboarding" : "/register");
  }
  return <main className="overflow-hidden">
    <section className="grid-bg min-h-screen border-b border-black/10 px-6">
      <nav className="mx-auto flex max-w-7xl items-center justify-between py-6"><div className="flex items-center gap-2 text-xl font-black"><span className="grid h-9 w-9 place-items-center rounded-xl bg-ink text-lime">O</span>onAIcode</div><div className="flex gap-3"><Link className="btn" href="/login">Войти</Link><Link className="btn btn-primary" href="/register">Начать</Link></div></nav>
      <div className="mx-auto grid max-w-7xl gap-12 py-24 lg:grid-cols-[1.1fr_.9fr] lg:items-center">
        <motion.div initial={{opacity:0,y:20}} animate={{opacity:1,y:0}}><div className="mb-6 inline-flex items-center gap-2 rounded-full border border-black bg-lime px-4 py-2 text-sm font-bold"><Sparkles size={16}/> CRM, которая сама себя настраивает</div><h1 className="max-w-4xl text-6xl font-black leading-[.95] tracking-[-.06em] md:text-8xl">Не ищите кнопку.<br/><span className="text-[#69706b]">Просто скажите.</span></h1><p className="mt-8 max-w-2xl text-xl leading-relaxed text-black/65">AI-оператор понимает ваш бизнес, строит воронки, двигает лиды и объясняет каждое изменение — под вашим контролем.</p><div className="mt-10 flex flex-wrap gap-4"><Link href="/register" className="btn btn-accent">Создать CRM <ArrowRight size={18}/></Link><a href="#sandbox" className="btn border border-black bg-white">Посмотреть preview</a></div></motion.div>
        <motion.div initial={{opacity:0,rotate:2,x:30}} animate={{opacity:1,rotate:-1,x:0}} className="card p-5"><div className="mb-4 flex items-center justify-between"><span className="font-bold">AI execution</span><span className="rounded-full bg-lime px-3 py-1 text-xs font-bold">Под контролем</span></div>{["Поиск клиентов без ответа", "Найдено 127 клиентов", "Подготовлено назначение Айдоса"].map(x=><div key={x} className="mb-2 flex items-center gap-3 rounded-xl bg-fog p-4"><span className="grid h-6 w-6 place-items-center rounded-full bg-ink text-white"><Check size={14}/></span><span>{x}</span></div>)}<div className="mt-4 rounded-xl border-2 border-ink bg-lime p-4"><p className="font-bold">Ожидает подтверждения</p><p className="mt-1 text-sm">Назначить Айдоса ответственным за 127 лидов?</p><div className="mt-4 flex gap-2"><button className="btn btn-primary py-2">Подтвердить</button><button className="btn border border-black py-2">Отмена</button></div></div></motion.div>
      </div>
    </section>
    <section className="mx-auto max-w-7xl px-6 py-24"><div className="grid gap-5 md:grid-cols-3">{[[Bot,"AI — оператор","Не советует со стороны, а выполняет разрешённые действия через backend tools."],[Workflow,"Любые процессы","Воронки, поля и автоматизации конфигурируются под ваш бизнес."],[Check,"Безопасные изменения","Tenant isolation, RBAC, журнал действий и HITL для риска."]].map(([Icon,title,text])=><div className="card p-7" key={String(title)}><Icon className="mb-10" size={34}/><h3 className="text-2xl font-black">{String(title)}</h3><p className="mt-3 leading-relaxed text-black/60">{String(text)}</p></div>)}</div></section>
    <section className="bg-ink px-6 py-24 text-white"><div className="mx-auto grid max-w-7xl gap-12 lg:grid-cols-2"><div><p className="text-lime">LOSS CALCULATOR</p><h2 className="mt-4 text-5xl font-black tracking-tight">Сколько теряется без системного follow-up?</h2><div className="mt-10 space-y-7">{[["Лидов в месяц",leads,setLeads,20,1000],["Средний чек, $",deal,setDeal,100,10000],["Потеря, %",loss,setLoss,1,50]].map(([label,val,set,min,max])=><label className="block" key={String(label)}><span className="flex justify-between"><b>{String(label)}</b><span>{Number(val).toLocaleString("ru-RU")}</span></span><input className="mt-3 w-full accent-[#c9ff47]" type="range" min={Number(min)} max={Number(max)} value={Number(val)} onChange={e=>(set as (x:number)=>void)(Number(e.target.value))}/></label>)}</div></div><div className="grid place-items-center rounded-[32px] border border-white/20 bg-white/5 p-10 text-center"><div><p className="text-white/50">Потенциальная потеря в месяц</p><motion.p key={missed} initial={{scale:.9,opacity:.5}} animate={{scale:1,opacity:1}} className="mt-4 text-7xl font-black text-lime">${missed.toLocaleString("ru-RU")}</motion.p><p className="mx-auto mt-6 max-w-md text-white/60">AI отмечает зависшие сделки и создаёт follow-up задачи до того, как клиент потеряется.</p></div></div></div></section>
    <section id="sandbox" className="grid-bg px-6 py-24"><div className="mx-auto max-w-7xl"><p className="font-bold text-black/50">AI ONBOARDING SANDBOX</p><h2 className="mt-3 text-5xl font-black">Опишите бизнес. Получите структуру.</h2><div className="mt-10 grid gap-6 lg:grid-cols-2"><div className="card p-6"><textarea value={prompt} onChange={e=>setPrompt(e.target.value)} className="input min-h-48 resize-none text-lg"/><div className="mt-4 flex flex-wrap gap-2">{[["Sales agency","Мы B2B sales agency. Лиды приходят с сайта, после встречи отправляем коммерческое предложение и проводим переговоры."],["Real estate","Агентство недвижимости получает заявки, уточняет бюджет, проводит показы и согласует сделку."],["Services","Сервисная компания принимает заявку, оценивает работу, выполняет заказ и получает оплату."]].map(([name,text])=><button onClick={()=>setPrompt(text)} key={name} className="rounded-full border px-3 py-1 text-sm">{name}</button>)}</div><button onClick={startOnboarding} disabled={prompt.trim().length<20} className="btn btn-accent mt-5 w-full"><Sparkles size={18}/>Создать защищённый preview</button><p className="mt-3 text-xs text-black/45">Для вызова tenant-scoped API потребуется вход или регистрация. Описание сохранится.</p></div><div className="card p-6"><div className="flex items-center gap-2 font-bold"><Sparkles size={18}/> Пример структуры</div><div className="mt-5 flex flex-wrap items-center gap-2">{["Новый лид","Связались","Встреча","КП","Переговоры","Сделка"].map((x,i)=><span key={x} className="contents"><span className="rounded-lg bg-fog px-3 py-2 text-sm font-bold">{x}</span>{i<5&&<ArrowRight size={14}/>}</span>)}</div><div className="mt-6 grid gap-3 sm:grid-cols-2"><div className="rounded-xl border p-4"><b>Custom Fields</b><p className="mt-2 text-sm text-black/60">budget · source · service_type</p></div><div className="rounded-xl border p-4"><b>Automation</b><p className="mt-2 text-sm text-black/60">New lead → create task</p></div></div><p className="mt-5 text-xs text-black/45">Это иллюстрация. Фактический typed blueprint создаёт backend и применяет только после HITL.</p></div></div></div></section>
  </main>;
}
