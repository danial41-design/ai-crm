"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { animate, stagger } from "animejs";
import { Logo } from "./Logo";
import { EASE_OUT, motionEnabled } from "./motion";

const LINKS = [
  { href: "#autopilot", label: "Возможности" },
  { href: "#ai", label: "AI" },
  { href: "#crm", label: "CRM" },
  { href: "#security", label: "Безопасность" },
  { href: "#architecture", label: "Архитектура" },
];

export function Nav() {
  const ref = useRef<HTMLElement>(null);
  const [lifted, setLifted] = useState(false);
  const [open, setOpen] = useState(false);

  // Entrance: the bar arrives with the hero, one item at a time.
  useEffect(() => {
    const el = ref.current;
    if (!el || !motionEnabled()) return;
    const items = el.querySelectorAll<HTMLElement>("[data-nav-item]");
    const a = animate(items, {
      opacity: [0, 1],
      translateY: [-10, 0],
      duration: 560,
      delay: stagger(50, { start: 420 }),
      ease: EASE_OUT,
    });
    return () => { a.pause(); };
  }, []);

  useEffect(() => {
    const onScroll = () => setLifted(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // The mobile sheet is a modal surface: lock the page and honour Escape.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [open]);

  return (
    <header ref={ref} className={`if-nav${lifted ? " is-lifted" : ""}`}>
      <div className="if-nav__inner">
        <Link href="/" className="if-nav__brand" data-nav-item aria-label="IFlowCRM — на главную">
          <Logo />
        </Link>

        <nav className="if-nav__links" aria-label="Разделы страницы">
          {LINKS.map((l) => (
            <a key={l.href} href={l.href} className="if-link-a" data-nav-item>
              {l.label}
            </a>
          ))}
        </nav>

        <div className="if-nav__actions">
          <Link href="/login" className="if-nav__login if-link-a" data-nav-item>
            Войти
          </Link>
          <Link href="/register" className="if-btn if-btn--primary if-btn--sm" data-nav-item>
            Попробовать
          </Link>
          <button
            type="button"
            className="if-nav__burger"
            aria-expanded={open}
            aria-controls="if-nav-sheet"
            onClick={() => setOpen((v) => !v)}
          >
            <span className="if-sr">{open ? "Закрыть меню" : "Открыть меню"}</span>
            <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
              <path
                d={open ? "M5 5l10 10M15 5L5 15" : "M3 6h14M3 13h14"}
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
          </button>
        </div>
      </div>

      <div id="if-nav-sheet" className="if-nav__sheet" hidden={!open}>
        {LINKS.map((l) => (
          <a key={l.href} href={l.href} onClick={() => setOpen(false)}>
            {l.label}
          </a>
        ))}
        <Link href="/login" onClick={() => setOpen(false)}>
          Войти
        </Link>
      </div>
    </header>
  );
}
