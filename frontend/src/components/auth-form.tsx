"use client";

import { ArrowLeft, ArrowRight, Check, Eye, EyeOff, LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useId, useState } from "react";
import { api, storeTokens, type AuthTokens } from "@/lib/api";
import { useHydrated } from "@/lib/use-hydrated";
import { Logo } from "@/components/landing/Logo";

type RegisterData = { full_name: string; email: string; password: string; organization_name: string; country: string; city: string; business_type: string; timezone: string; currency: string };
const initialRegistration: RegisterData = { full_name: "", email: "", password: "", organization_name: "", country: "KZ", city: "", business_type: "", timezone: "Asia/Almaty", currency: "KZT" };
const countryDefaults: Record<string, Pick<RegisterData, "timezone" | "currency">> = {
  KZ: { timezone: "Asia/Almaty", currency: "KZT" }, KG: { timezone: "Asia/Bishkek", currency: "KGS" },
  UZ: { timezone: "Asia/Tashkent", currency: "UZS" }, RU: { timezone: "Europe/Moscow", currency: "RUB" },
};

function Field({ label, name, children, action }: { label: string; name: string; children: React.ReactNode; action?: React.ReactNode }) {
  return <div className="auth-field"><div className="auth-field__label-row"><label htmlFor={name}>{label}</label>{action}</div>{children}<div className="auth-field__error" aria-live="polite" /></div>;
}

function PasswordInput({ value, onChange, showRequirement, autoComplete }: { value?: string; onChange?: (value: string) => void; showRequirement?: boolean; autoComplete: string }) {
  const [visible, setVisible] = useState(false);
  const [focused, setFocused] = useState(false);
  return <><div className="auth-password">
    <input id="password" className="auth-input" name="password" type={visible ? "text" : "password"} minLength={showRequirement ? 10 : undefined} required autoComplete={autoComplete} placeholder="Введите пароль" value={value} onChange={onChange ? (event) => onChange(event.target.value) : undefined} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} />
    <button className="auth-password__toggle" type="button" onClick={() => setVisible((current) => !current)} aria-label={visible ? "Скрыть пароль" : "Показать пароль"} aria-pressed={visible}>{visible ? <EyeOff size={18}/> : <Eye size={18}/>}</button>
  </div>{showRequirement && <p className={`auth-requirement ${focused ? "is-visible" : ""}`}><Check size={13}/> Минимум 10 символов</p>}</>;
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter(); const hydrated = useHydrated(); const formId = useId();
  const [error, setError] = useState(""); const [loading, setLoading] = useState(false); const [remember, setRemember] = useState(true);
  const [step, setStep] = useState<1 | 2>(1); const [registration, setRegistration] = useState(initialRegistration);
  useEffect(() => {
    if (mode !== "register") return;
    const task = window.setTimeout(() => {
      try { const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone; if (timezone) setRegistration((current) => ({ ...current, timezone })); } catch {}
    }, 0);
    return () => window.clearTimeout(task);
  }, [mode]);
  function update<K extends keyof RegisterData>(key: K, value: RegisterData[K]) { setRegistration((current) => ({ ...current, [key]: value })); }
  function continueRegistration(event: FormEvent<HTMLFormElement>) { event.preventDefault(); setError(""); if (!event.currentTarget.reportValidity()) return; setStep(2); }

  async function submitLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (loading) return; setError(""); setLoading(true); const form = new FormData(event.currentTarget);
    try { const result = await api<AuthTokens>("/auth/login", { method: "POST", body: JSON.stringify({ email: form.get("email"), password: form.get("password") }) }); storeTokens(result, remember); router.push("/clients"); }
    catch (reason) { const message = reason instanceof Error ? reason.message : "Не удалось войти"; setError(message === "Invalid credentials" ? "Неверный email или пароль." : message); }
    finally { setLoading(false); }
  }
  async function submitRegistration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (loading) return; setError(""); setLoading(true);
    try { const result = await api<AuthTokens>("/auth/register", { method: "POST", body: JSON.stringify(registration) }); storeTokens(result); router.push("/onboarding"); }
    catch (reason) { const message = reason instanceof Error ? reason.message : "Не удалось создать пространство"; setError(message === "Email already registered" ? "Аккаунт с таким email уже существует." : message); }
    finally { setLoading(false); }
  }

  if (mode === "login") return <section className="auth-form-wrap auth-page-enter" aria-labelledby={`${formId}-title`}>
    <Link href="/" className="auth-logo" aria-label="IFlowCRM — на главную"><Logo size={34}/></Link>
    <div className="auth-heading"><p className="auth-eyebrow">С возвращением</p><h1 id={`${formId}-title`}>Продолжим работу<br/>с клиентами</h1><p>Войдите в IFlowCRM, чтобы управлять продажами, диалогами и работой AI.</p></div>
    <form method="post" onSubmit={submitLogin} className="auth-form" aria-busy={loading}>
      <Field label="Email" name="email"><input id="email" className="auth-input" name="email" type="email" required autoComplete="email" placeholder="hello@company.kz"/></Field>
      <Field label="Пароль" name="password" action={<Link href="/login" className="auth-field-link">Забыли пароль?</Link>}><PasswordInput autoComplete="current-password"/></Field>
      <label className="auth-check"><input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)}/><span><Check size={13}/></span>Запомнить меня</label>
      <div className="auth-form-error" role="alert">{error}</div>
      <button className="auth-primary" disabled={loading || !hydrated}>{loading ? <><LoaderCircle className="auth-spin" size={18}/> Входим...</> : <>Войти <ArrowRight size={18}/></>}</button>
    </form>
    <p className="auth-switch">Нет аккаунта? <Link href="/register">Создать пространство</Link></p>
  </section>;

  const defaults = countryDefaults[registration.country];
  return <section className="auth-form-wrap auth-register-form auth-page-enter" aria-labelledby={`${formId}-title`}>
    <div className="auth-register-top"><Link href="/" className="auth-logo" aria-label="IFlowCRM — на главную"><Logo size={34}/></Link><span>Шаг {step} из 2</span></div>
    <div className="auth-progress" aria-label={`Шаг ${step} из 2`}><i className="is-complete"/><i className={step === 2 ? "is-complete" : ""}/><i/><span>Аккаунт</span><span>Компания</span><span>Настройка AI</span></div>
    {step === 1 ? <form key="account" onSubmit={continueRegistration} className="auth-form auth-step">
      <div className="auth-heading"><p className="auth-eyebrow">Ваш аккаунт</p><h1 id={`${formId}-title`}>Начните работу с IFlowCRM</h1><p>Создайте аккаунт — настройка CRM займёт несколько минут.</p></div>
      <Field label="Ваше имя *" name="full_name"><input id="full_name" className="auth-input" name="full_name" required minLength={2} autoComplete="name" placeholder="Даниял" value={registration.full_name} onChange={(event) => update("full_name", event.target.value)}/></Field>
      <Field label="Email *" name="email"><input id="email" className="auth-input" name="email" type="email" required autoComplete="email" placeholder="danial@company.kz" value={registration.email} onChange={(event) => update("email", event.target.value)}/></Field>
      <Field label="Пароль *" name="password"><PasswordInput autoComplete="new-password" showRequirement value={registration.password} onChange={(value) => update("password", value)}/></Field>
      <button className="auth-primary">Продолжить <ArrowRight size={18}/></button><p className="auth-switch">Уже есть аккаунт? <Link href="/login">Войти</Link></p>
    </form> : <form key="workspace" onSubmit={submitRegistration} className="auth-form auth-step" aria-busy={loading}>
      <div className="auth-heading"><p className="auth-eyebrow">Рабочее пространство</p><h1 id={`${formId}-title`}>Создайте рабочее пространство</h1><p>Расскажите немного о компании. Остальное IFlowCRM настроит вместе с вами.</p></div>
      <Field label="Название компании *" name="organization_name"><input id="organization_name" className="auth-input" required autoComplete="organization" placeholder="Dental Center" value={registration.organization_name} onChange={(event) => update("organization_name", event.target.value)}/></Field>
      <div className="auth-field-grid"><Field label="Страна *" name="country"><select id="country" className="auth-input auth-select" required value={registration.country} onChange={(event) => { const country = event.target.value; setRegistration((current) => ({ ...current, country, ...(countryDefaults[country] ?? {}) })); }}><option value="KZ">🇰🇿 Казахстан</option><option value="KG">🇰🇬 Кыргызстан</option><option value="UZ">🇺🇿 Узбекистан</option><option value="RU">🇷🇺 Россия</option></select></Field>
      <Field label="Город *" name="city"><input id="city" className="auth-input" required autoComplete="address-level2" list="city-options" placeholder="Астана" value={registration.city} onChange={(event) => update("city", event.target.value)}/><datalist id="city-options"><option value="Астана"/><option value="Алматы"/><option value="Шымкент"/></datalist></Field></div>
      <Field label="Тип бизнеса *" name="business_type"><select id="business_type" className="auth-input auth-select" required value={registration.business_type} onChange={(event) => update("business_type", event.target.value)}><option value="" disabled>Выберите направление</option>{['Услуги','Образование','Медицина','Стоматология','Недвижимость','Авто','Розничная торговля','Оптовая торговля','E-commerce','Консалтинг','Другое'].map((item) => <option key={item}>{item}</option>)}</select></Field>
      <details className="auth-advanced"><summary>Дополнительные настройки</summary><div className="auth-field-grid"><Field label="Часовой пояс" name="timezone"><input id="timezone" className="auth-input" required value={registration.timezone} onChange={(event) => update("timezone", event.target.value)}/></Field><Field label="Валюта" name="currency"><input id="currency" className="auth-input" required minLength={3} maxLength={3} value={registration.currency} onChange={(event) => update("currency", event.target.value.toUpperCase())}/></Field></div>{defaults && <p>По умолчанию: {defaults.currency} · {defaults.timezone}</p>}</details>
      <div className="auth-form-error" role="alert">{error}</div><button className="auth-primary" disabled={loading || !hydrated}>{loading ? <><LoaderCircle className="auth-spin" size={18}/> Создаём пространство...</> : <>Создать пространство <ArrowRight size={18}/></>}</button>
      <button type="button" className="auth-back" onClick={() => { setError(""); setStep(1); }} disabled={loading}><ArrowLeft size={16}/> Назад</button>
    </form>}
  </section>;
}
