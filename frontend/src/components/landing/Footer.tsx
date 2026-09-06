"use client";

import { Logo } from "./Logo";

const COLUMNS = [
  {
    title: "Продукт",
    links: [
      { label: "AI Autopilot", href: "#autopilot" },
      { label: "CRM", href: "#crm" },
      { label: "База знаний", href: "#knowledge" },
      { label: "Безопасность", href: "#security" },
    ],
  },
  {
    title: "Ресурсы",
    links: [
      { label: "Документация", href: "/docs" },
      { label: "API", href: "/docs/api" },
    ],
  },
  {
    title: "Компания",
    links: [{ label: "Контакты", href: "/contacts" }],
  },
  {
    title: "Правовое",
    links: [
      { label: "Конфиденциальность", href: "/privacy" },
      { label: "Условия", href: "/terms" },
    ],
  },
];

export function Footer() {
  return (
    <footer className="if-footer">
      <div className="if-shell if-footer__inner">
        <div className="if-footer__brand">
          <Logo />
          <p className="if-body">Универсальная AI-first CRM.</p>
        </div>

        <nav className="if-footer__cols" aria-label="Разделы сайта">
          {COLUMNS.map((c) => (
            <div key={c.title}>
              <p className="if-label">{c.title}</p>
              <ul>
                {/* Plain anchors on purpose: /docs, /contacts, /privacy and
                    /terms are not built yet, and next/link would prefetch them
                    into a 404 on every visit. */}
                {c.links.map((l) => (
                  <li key={l.label}>
                    <a href={l.href} className="if-link-a">
                      {l.label}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
      </div>

      <div className="if-shell if-footer__base">
        <span>© {new Date().getFullYear()} IFlowCRM</span>
      </div>
    </footer>
  );
}
