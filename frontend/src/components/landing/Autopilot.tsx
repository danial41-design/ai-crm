"use client";

import { useEffect, useRef } from "react";
import { createDrawable, createTimeline, stagger } from "animejs";
import { Section } from "./Section";
import { EASE_OUT, LINEAR, OUT_4, motionEnabled, useInView } from "./motion";

const ACTIONS = [
  { label: "Понял сообщение", note: "текст и голос" },
  { label: "Нашёл клиента", note: "контакт и компания" },
  { label: "Изучил историю", note: "весь диалог" },
  { label: "Проверил базу знаний", note: "RAG по документам" },
  { label: "Ответил", note: "в том же канале" },
  { label: "Создал лид", note: "с полями и суммой" },
  { label: "Перевёл сделку", note: "разрешённый этап" },
  { label: "Поставил задачу", note: "менеджеру" },
];

const STATEMENT = "Он действует.";

/**
 * Section 02 — the difference between an assistant and an operator.
 *
 * The claim is made typographically, then immediately evidenced: eight real
 * actions arrive one at a time along a line that draws itself downward.
 */
export function Autopilot() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.3 });

  useEffect(() => {
    const el = ref.current;
    if (!el || !seen || !motionEnabled()) return;

    const tl = createTimeline({ defaults: { ease: EASE_OUT } });

    tl.add(el.querySelectorAll<HTMLElement>("[data-char]"), {
      opacity: [0, 1],
      translateY: [26, 0],
      rotate: [4, 0],
      duration: 760,
      delay: stagger(34),
    })
      .add(
        createDrawable(el.querySelectorAll<SVGLineElement>("[data-spine]")),
        { draw: ["0 0", "0 1"], duration: ACTIONS.length * 190 + 400, ease: LINEAR },
        360,
      )
      .add(
        el.querySelectorAll<HTMLElement>("[data-act]"),
        { opacity: [0, 1], translateX: [-14, 0], duration: 620, delay: stagger(190) },
        420,
      )
      .add(
        el.querySelectorAll<HTMLElement>("[data-act-dot]"),
        { opacity: [0, 1], scale: [0, 1], duration: 460, delay: stagger(190), ease: OUT_4 },
        420,
      );

    return () => { tl.pause(); };
  }, [seen]);

  return (
    <Section id="autopilot" mist labelledBy="if-autopilot-title" className="if-auto">
      <div className="if-auto__grid" ref={ref}>
        <div className="if-auto__copy">
          <p className="if-eyebrow" data-r>
            AI Autopilot
          </p>
          <h2 className="if-h2" id="if-autopilot-title" data-r>
            AI, который не просто отвечает.
          </h2>

          <p className="if-auto__statement" aria-label={STATEMENT}>
            {Array.from(STATEMENT).map((ch, i) => (
              <span key={i} data-char aria-hidden="true" className={i > 2 ? "if-cy" : undefined}>
                {ch === " " ? " " : ch}
              </span>
            ))}
          </p>

          <p className="if-body if-auto__note" data-r>
            Каждое действие проходит через реестр инструментов и журнал аудита. Менеджер может
            поставить автопилот на паузу и продолжить диалог сам — в любой момент.
          </p>
        </div>

        <ol className="if-auto__stream">
          <svg className="if-auto__spine" viewBox="0 0 2 100" preserveAspectRatio="none" aria-hidden="true">
            <line data-spine x1="1" y1="0" x2="1" y2="100" stroke="var(--if-cyan-line)" strokeWidth="2" />
          </svg>
          {ACTIONS.map((a, i) => (
            <li key={a.label} data-act className="if-auto__act">
              <span data-act-dot className="if-auto__dot" aria-hidden="true" />
              <span className="if-auto__index if-mono">{String(i + 1).padStart(2, "0")}</span>
              <span className="if-auto__label">{a.label}</span>
              <span className="if-auto__meta">{a.note}</span>
            </li>
          ))}
        </ol>
      </div>
    </Section>
  );
}
