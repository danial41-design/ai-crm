"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { api, storeTokens, type AuthTokens } from "@/lib/api";
import { useHydrated } from "@/lib/use-hydrated";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const hydrated = useHydrated();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(""); setLoading(true);
    const form = new FormData(event.currentTarget);
    const payload = Object.fromEntries(form.entries());
    try {
      const result = await api<AuthTokens>(`/auth/${mode}`, {method:"POST",body:JSON.stringify(payload)});
      storeTokens(result); router.push(mode === "register" ? "/onboarding" : "/clients");
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка"); } finally { setLoading(false); }
  }
  // method="post" is a safety net, not the happy path: if a submit ever escapes the
  // handler (a click before hydration completes), the browser must not put the
  // password in a URL query string, where it would reach access logs and history.
  return <form method="post" onSubmit={submit} className="card w-full max-w-lg p-8">
    <Link href="/" className="text-xl font-black">onAIcode</Link>
    <h1 className="mt-8 text-4xl font-black">{mode === "login" ? "С возвращением" : "Создайте свою CRM"}</h1>
    <p className="mt-2 text-black/55">{mode === "login" ? "Войдите в рабочее пространство." : "Компания и Owner создаются одной безопасной транзакцией."}</p>
    <div className="mt-8 space-y-4">
      {mode === "register" && <><input className="input" name="full_name" placeholder="Ваше имя" required/><input className="input" name="organization_name" placeholder="Название компании" required/><div className="grid grid-cols-2 gap-3"><input className="input" name="country" placeholder="KZ" defaultValue="KZ" required/><input className="input" name="city" placeholder="Алматы" required/></div><div className="grid grid-cols-2 gap-3"><input className="input" name="timezone" defaultValue="Asia/Almaty" required/><input className="input" name="currency" defaultValue="KZT" required/></div><input className="input" name="business_type" placeholder="Тип бизнеса" required/></>}
      <input className="input" name="email" type="email" placeholder="Email" required/><input className="input" name="password" type="password" minLength={10} placeholder="Пароль" required/>
    </div>
    {error && <p className="mt-4 rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
    <button disabled={loading || !hydrated} className="btn btn-accent mt-6 w-full disabled:opacity-70">{loading ? "Подождите…" : mode === "login" ? "Войти" : "Создать пространство"}<ArrowRight size={18}/></button>
    <p className="mt-6 text-center text-sm text-black/55">{mode === "login" ? <>Нет аккаунта? <Link className="font-bold text-black" href="/register">Регистрация</Link></> : <>Уже есть аккаунт? <Link className="font-bold text-black" href="/login">Войти</Link></>}</p>
  </form>;
}
