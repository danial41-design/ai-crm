"use client";

import { useEffect, useRef, useState } from "react";
import { createTimer } from "animejs";
import { Section } from "./Section";
import { motionEnabled, useCountUp, useInView } from "./motion";

const STAGES = ["Новый", "Квалификация", "Переговоры", "Предложение", "Сделка"];

/** What happens between two stages, and who is allowed to do it. */
const MOVES = [
  { label: "AI квалифицировал", mode: "auto" },
  { label: "AI распознал намерение", mode: "auto" },
  { label: "AI поставил задачу", mode: "auto" },
  { label: "Нужно подтверждение человека", mode: "hitl" },
] as const;

const PROBABILITY = [12, 34, 58, 76, 92];

/**
 * Section 04 — the pipeline moves itself.
 *
 * The lead advances on a loop while the action that moved it appears between
 * the two stages, tagged as autonomous or as waiting for a person. The last
 * transition is deliberately the one AI is not allowed to make alone.
 */
export function Pipeline() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.35 });
  const [step, setStep] = useState(0);
  const probability = useCountUp(PROBABILITY[step], seen, 700);

  useEffect(() => {
    if (!seen || !motionEnabled()) return;
    // The pause at the HITL step is longer: that beat is the point.
    const timer = createTimer({
      duration: 2400,
      loop: true,
      onLoop: () => setStep((s) => (s + 1) % STAGES.length),
    });
    return () => { timer.pause(); };
  }, [seen]);

  const move = step > 0 ? MOVES[step - 1] : null;

  return (
    <Section id="pipeline" mist labelledBy="if-pipe-title" className="if-pipe">
      <div className="if-head" data-r>
        <p className="if-eyebrow">Pipeline</p>
        <h2 className="if-h2" id="if-pipe-title">
          Воронка, которая <span className="if-cy">движется сама</span>.
        </h2>
        <p className="if-lead">
          AI переводит лид только по разрешённым переходам. Рискованные и критичные шаги остаются за
          человеком — они помечены отдельно и ждут подтверждения.
        </p>
      </div>

      <div className="if-pipe__board" ref={ref} data-r>
        <div className="if-pipe__track" role="list" aria-label="Этапы воронки">
          {STAGES.map((s, i) => (
            <div
              key={s}
              role="listitem"
              className={`if-pipe__stage${i === step ? " is-on" : ""}${i < step ? " is-done" : ""}`}
            >
              <span className="if-pipe__stage-bar" aria-hidden="true" />
              <span className="if-pipe__stage-name">{s}</span>
            </div>
          ))}

          <div className="if-pipe__lane" aria-hidden="true">
            <article className="if-pipe__card" style={{ "--step": step } as React.CSSProperties}>
              <span className="if-pipe__card-dot" />
              <b>Оптовая поставка</b>
              <i>ТОО «Астра» · WhatsApp</i>
              <span className="if-pipe__card-p if-mono">{probability}%</span>
            </article>
          </div>
        </div>

        <div className="if-pipe__moves" aria-live="polite">
          {move ? (
            <span
              key={step}
              className={`if-pipe__move if-pipe__move--${move.mode}`}
              // Midpoint of the two stages the lead just moved between.
              style={{ "--at": step / STAGES.length } as React.CSSProperties}
            >
              <span className="if-pipe__move-tag">{move.mode === "auto" ? "AI" : "HITL"}</span>
              {move.label}
            </span>
          ) : (
            <span className="if-pipe__move if-pipe__move--idle" style={{ "--at": 0.1 } as React.CSSProperties}>
              <span className="if-pipe__move-tag">IN</span>
              Входящее сообщение создало лид
            </span>
          )}
        </div>
      </div>

      <dl className="if-pipe__legend" data-r>
        <div>
          <dt>
            <span className="if-chip if-chip--on">
              <span className="if-chip__dot" />
              Автономно
            </span>
          </dt>
          <dd className="if-body">
            Ответы, квалификация, создание сущностей, разрешённые переходы, задачи.
          </dd>
        </div>
        <div>
          <dt>
            <span className="if-chip">
              <span className="if-chip__dot" />
              Через человека
            </span>
          </dt>
          <dd className="if-body">
            Рискованные действия, критичные смены статуса, массовые операции, удаление.
          </dd>
        </div>
      </dl>
    </Section>
  );
}
