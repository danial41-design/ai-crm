"use client";

import { useEffect, useRef, useState } from "react";
import { animate } from "animejs";
import { Section } from "./Section";
import { EASE_OUT, motionEnabled } from "./motion";

const MODULES = [
  "Контакты",
  "Компании",
  "Лиды",
  "Сделки",
  "Задачи",
  "Календарь",
  "Товары",
  "Воронки",
  "База знаний",
];

const R = 39; // ring radius, percent of the stage
const point = (i: number) => {
  const rad = ((i * 360) / MODULES.length - 90) * (Math.PI / 180);
  return { x: 50 + Math.cos(rad) * R, y: 50 + Math.sin(rad) * R };
};

/**
 * Section 07 — the CRM as one wired system rather than a feature grid.
 * Touching any module draws its live connection to the AI core.
 */
export function CRMModules() {
  const ref = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (el === null || active === null || !motionEnabled()) return;
    const line = el.querySelector<SVGLineElement>(`[data-wire="${active}"]`);
    if (!line) return;
    const a = animate(line, {
      strokeDashoffset: [1, 0],
      opacity: [0, 1],
      duration: 520,
      ease: EASE_OUT,
    });
    return () => { a.pause(); };
  }, [active]);

  return (
    <Section id="crm" labelledBy="if-crm-title" className="if-mod">
      <div className="if-head" data-r>
        <p className="if-eyebrow">CRM</p>
        <h2 className="if-h2" id="if-crm-title">
          Модули не живут отдельно.
          <br />
          Они <span className="if-cy">подключены к ядру</span>.
        </h2>
        <p className="if-lead">
          Контакты, компании, лиды, сделки, задачи, календарь, товары и воронки — с импортом из CSV и
          Excel. AI работает с теми же объектами, что и менеджер.
        </p>
      </div>

      <div className="if-mod__stage" ref={ref} data-r>
        <img
          className="if-mod__plate"
          src="/iflow/ecosystem.webp"
          alt=""
          aria-hidden="true"
          width={1180}
          height={659}
          loading="lazy"
          decoding="async"
        />
        <svg className="if-mod__wires" viewBox="0 0 100 100" fill="none" aria-hidden="true" preserveAspectRatio="none">
          {MODULES.map((m, i) => {
            const p = point(i);
            return (
              <line
                key={`base-${m}`}
                x1="50"
                y1="50"
                x2={p.x}
                y2={p.y}
                stroke="var(--if-hairline-strong)"
                strokeWidth="1"
                vectorEffect="non-scaling-stroke"
              />
            );
          })}
          {MODULES.map((m, i) => {
            const p = point(i);
            return (
              <line
                key={`live-${m}`}
                data-wire={i}
                x1="50"
                y1="50"
                x2={p.x}
                y2={p.y}
                stroke="#27bceb"
                strokeWidth="2"
                pathLength={1}
                strokeDasharray="1"
                strokeDashoffset={active === i ? 0 : 1}
                opacity={active === i ? 1 : 0}
                vectorEffect="non-scaling-stroke"
              />
            );
          })}
        </svg>

        <div className="if-mod__hub">
          <span className="if-mod__hub-ring" aria-hidden="true" />
          <img src="/iflow/core-sm.webp" alt="" aria-hidden="true" width={420} height={420} loading="lazy" decoding="async" />
          <span className="if-mod__hub-label">AI</span>
        </div>

        <ul className="if-mod__ring">
          {MODULES.map((m, i) => {
            const p = point(i);
            return (
              <li
                key={m}
                className={`if-mod__node${active === i ? " is-on" : ""}`}
                style={{ left: `${p.x}%`, top: `${p.y}%` }}
              >
                <button
                  type="button"
                  onMouseEnter={() => setActive(i)}
                  onMouseLeave={() => setActive((v) => (v === i ? null : v))}
                  onFocus={() => setActive(i)}
                  onBlur={() => setActive((v) => (v === i ? null : v))}
                >
                  {m}
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      <ul className="if-mod__grid" data-r>
        {MODULES.map((m) => (
          <li key={m}>{m}</li>
        ))}
      </ul>
    </Section>
  );
}
