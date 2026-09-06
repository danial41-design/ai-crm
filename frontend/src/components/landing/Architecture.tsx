"use client";

import { useEffect, useRef } from "react";
import { animate, createDrawable, createTimeline, stagger } from "animejs";
import { Section } from "./Section";
import { EASE_OUT, INOUT_2, motionEnabled, useInView } from "./motion";

const CHAIN = [
  { name: "Клиент", note: "сообщение" },
  { name: "Канал", note: "WAHA · webhook" },
  { name: "AI Orchestrator", note: "контекст, план, вызовы", core: true },
  { name: "Tool Registry", note: "только разрешённые инструменты" },
  { name: "CRM Services", note: "лиды, сделки, задачи" },
  { name: "Database", note: "PostgreSQL · pgvector" },
];

const GUARDS = [
  { name: "RBAC", note: "роли и права" },
  { name: "HITL", note: "подтверждение человека" },
  { name: "Audit Log", note: "кто, что, когда" },
  { name: "Multi-tenant", note: "изоляция данных" },
  { name: "Guardrails", note: "границы действий" },
];

/**
 * Section 08 — for the technical buyer. The chain is the product; the dashed
 * envelope around it is the answer to "what stops it doing something stupid".
 */
export function Architecture() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.2 });

  useEffect(() => {
    const el = ref.current;
    if (!el || !seen || !motionEnabled()) return;

    const tl = createTimeline({ defaults: { ease: EASE_OUT } });
    tl.add(
      createDrawable(el.querySelectorAll<SVGLineElement>("[data-arch-spine]")),
      { draw: ["0 0", "0 1"], duration: 1500, ease: INOUT_2 },
      0,
    )
      .add(
        el.querySelectorAll<HTMLElement>("[data-arch-node]"),
        { opacity: [0, 1], translateY: [14, 0], duration: 620, delay: stagger(150) },
        200,
      )
      .add(
        el.querySelectorAll<HTMLElement>("[data-guard]"),
        { opacity: [0, 1], scale: [0.92, 1], duration: 560, delay: stagger(90) },
        900,
      );

    const packet = animate(el.querySelector<SVGCircleElement>("[data-arch-packet]")!, {
      translateY: [0, 100],
      opacity: [0, 1, 1, 0],
      duration: 3200,
      delay: 1400,
      loop: true,
      ease: INOUT_2,
    });

    return () => {
      tl.pause();
      packet.pause();
    };
  }, [seen]);

  return (
    <Section id="architecture" mist labelledBy="if-arch-title" className="if-arch">
      <div className="if-head" data-r>
        <p className="if-eyebrow">Архитектура</p>
        <h2 className="if-h2" id="if-arch-title">
          AI внутри.
          <br />
          <span className="if-cy">Контроль</span> снаружи.
        </h2>
        <p className="if-lead">
          AI не обращается к базе напрямую. Он вызывает зарегистрированные инструменты, а те
          проверяют права, лимиты и необходимость подтверждения — и пишут след в журнал.
        </p>
      </div>

      <div className="if-arch__envelope" ref={ref} data-r>
        <p className="if-arch__envelope-label if-label">Контур контроля</p>

        <ul className="if-arch__guards">
          {GUARDS.map((g) => (
            <li key={g.name} data-guard className="if-arch__guard">
              <b>{g.name}</b>
              <i>{g.note}</i>
            </li>
          ))}
        </ul>

        <div className="if-arch__chain">
          <svg className="if-arch__spine" viewBox="0 0 2 100" preserveAspectRatio="none" aria-hidden="true">
            <line data-arch-spine x1="1" y1="0" x2="1" y2="100" stroke="var(--if-hairline-strong)" strokeWidth="2" />
            <circle data-arch-packet cx="1" cy="0" r="2" fill="#27bceb" opacity="0" />
          </svg>

          {CHAIN.map((c) => (
            <div key={c.name} data-arch-node className={`if-arch__node${c.core ? " is-core" : ""}`}>
              <b>{c.name}</b>
              <i>{c.note}</i>
            </div>
          ))}
        </div>
      </div>
    </Section>
  );
}
