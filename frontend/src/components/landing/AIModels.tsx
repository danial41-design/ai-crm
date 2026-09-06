"use client";

import { useEffect, useRef } from "react";
import { createDrawable, animate, stagger } from "animejs";
import { Section } from "./Section";
import { INOUT_2, motionEnabled, useInView } from "./motion";

const PROVIDERS = ["OpenAI", "Anthropic Claude", "Google Gemini", "OpenRouter"];

/**
 * Section 09 — provider independence, stated quietly. Third-party names are
 * set in the same weight as body copy: they are inputs, not the product.
 */
export function AIModels() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.3 });

  useEffect(() => {
    const el = ref.current;
    if (!el || !seen || !motionEnabled()) return;
    const draw = animate(createDrawable(el.querySelectorAll<SVGPathElement>("[data-fan]")), {
      draw: ["0 0", "0 1"],
      duration: 900,
      delay: stagger(90),
      ease: INOUT_2,
    });
    return () => { draw.pause(); };
  }, [seen]);

  return (
    <Section labelledBy="if-models-title" className="if-models">
      <div className="if-head" data-r>
        <p className="if-eyebrow">Мультимодельность</p>
        <h2 className="if-h2" id="if-models-title">
          Не зависим от <span className="if-cy">одной модели</span>.
        </h2>
        <p className="if-lead">
          Роутер выбирает провайдера под задачу и бюджет. Смена модели не меняет ни данные, ни
          правила действий — они живут в реестре инструментов, а не в промпте.
        </p>
      </div>

      <div className="if-models__stage" ref={ref} data-r>
        <div className="if-models__node is-brand">IFlowCRM</div>
        <div className="if-models__node is-router">
          <b>AI Router</b>
          <i>задача · стоимость · лимиты</i>
        </div>

        <svg className="if-models__fan" viewBox="0 0 1000 90" fill="none" aria-hidden="true" preserveAspectRatio="none">
          {[125, 375, 625, 875].map((x) => (
            <path
              key={x}
              data-fan
              d={`M500 0 C 500 46, ${x} 40, ${x} 88`}
              stroke="var(--if-hairline-strong)"
              strokeWidth="1.2"
            />
          ))}
        </svg>

        <ul className="if-models__providers">
          {PROVIDERS.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      </div>
    </Section>
  );
}
