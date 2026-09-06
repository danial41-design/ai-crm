"use client";

import { useEffect, useRef, useState } from "react";
import { animate, createTimer, stagger } from "animejs";
import { Section } from "./Section";
import { EASE_OUT, motionEnabled, useInView } from "./motion";

const AI_CAN = ["Отвечает клиенту", "Квалифицирует лид", "Создаёт сущности", "Обновляет поля", "Ставит задачи"];
const HUMAN_ONLY = ["Рискованные действия", "Критичные смены статуса", "Массовые операции", "Удаление данных"];

const REPLY = {
  ai: {
    author: "IFlowCRM · Autopilot",
    text: "Собрал спецификацию по вашему объёму и поставил задачу менеджеру на согласование сроков.",
  },
  human: {
    author: "Айдос · менеджер",
    text: "Подключился к диалогу. Автопилот на паузе — дальше веду сделку сам.",
  },
} as const;

/**
 * Section 05 — control. The same conversation, two drivers: the switch is the
 * product's actual escape hatch, not a decorative toggle.
 */
export function HumanAI() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.3 });
  const [mode, setMode] = useState<"ai" | "human">("ai");
  const [held, setHeld] = useState(false);

  // Demonstrates itself until the visitor takes the switch over.
  useEffect(() => {
    if (!seen || held || !motionEnabled()) return;
    const timer = createTimer({
      duration: 4200,
      loop: true,
      onLoop: () => setMode((m) => (m === "ai" ? "human" : "ai")),
    });
    return () => { timer.pause(); };
  }, [seen, held]);

  // Re-stagger whichever column just took the lead.
  useEffect(() => {
    const el = ref.current;
    if (!el || !motionEnabled()) return;
    const items = el.querySelectorAll<HTMLElement>(`[data-col="${mode}"] li`);
    const bubble = el.querySelector<HTMLElement>("[data-bubble]");
    const a = animate(items, {
      opacity: [0.55, 1],
      translateX: [-6, 0],
      duration: 460,
      delay: stagger(50),
      ease: EASE_OUT,
    });
    const b = bubble ? animate(bubble, { opacity: [0, 1], translateY: [10, 0], duration: 520, ease: EASE_OUT }) : null;
    return () => {
      a.pause();
      b?.pause();
    };
  }, [mode]);

  const reply = REPLY[mode];

  return (
    <Section id="security" mist labelledBy="if-human-title" className="if-human">
      <div className="if-head if-human__head" data-r>
        <p className="if-eyebrow">Human-in-the-Loop</p>
        <h2 className="if-h2" id="if-human-title">
          Автопилот, когда можно.
          <br />
          <span className="if-cy">Человек</span>, когда нужно.
        </h2>
      </div>

      <div className="if-human__grid" ref={ref}>
        <div className={`if-human__col${mode === "ai" ? " is-on" : ""}`} data-col="ai" data-r>
          <p className="if-label">AI Autopilot</p>
          <ul className="if-human__list">
            {AI_CAN.map((x) => (
              <li key={x}>
                <span aria-hidden="true" className="if-human__tick" />
                {x}
              </li>
            ))}
          </ul>
        </div>

        <div className="if-human__center" data-r>
          <button
            type="button"
            role="switch"
            aria-checked={mode === "ai"}
            className={`if-switch${mode === "ai" ? " is-ai" : ""}`}
            onClick={() => {
              setHeld(true);
              setMode((m) => (m === "ai" ? "human" : "ai"));
            }}
          >
            <span className="if-switch__track" aria-hidden="true">
              <span className="if-switch__knob" />
            </span>
            <span className="if-switch__labels">
              <span>AI Autopilot</span>
              <span>Manual control</span>
            </span>
          </button>

          <article className="if-card if-human__bubble" data-bubble>
            <p className="if-label">{reply.author}</p>
            <p className="if-human__bubble-text">{reply.text}</p>
          </article>

          <p className="if-human__hint if-body">
            {held ? "Режим переключён вручную." : "Нажмите, чтобы переключить режим."}
          </p>
        </div>

        <div className={`if-human__col${mode === "human" ? " is-on" : ""}`} data-col="human" data-r>
          <p className="if-label">Только с подтверждением</p>
          <ul className="if-human__list">
            {HUMAN_ONLY.map((x) => (
              <li key={x}>
                <span aria-hidden="true" className="if-human__tick if-human__tick--hold" />
                {x}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Section>
  );
}
