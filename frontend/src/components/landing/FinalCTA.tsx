"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { animate, stagger } from "animejs";
import { ArrowRight } from "./Icons";
import { Section } from "./Section";
import { AICore } from "./AICore";
import { EASE_INOUT, motionEnabled, useInView } from "./motion";

const SATELLITES = ["Диалоги", "Лиды", "Сделки", "Задачи", "Знания", "Календарь"];

/**
 * Section 11 — the close. The ecosystem the page spent its length expanding
 * collapses back into the single object it started from.
 */
export function FinalCTA() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.4 });

  useEffect(() => {
    const el = ref.current;
    if (!el || !seen || !motionEnabled()) return;
    const arms = el.querySelectorAll<HTMLElement>("[data-arm]");
    const a = animate(arms, {
      scale: [1, 0.06],
      opacity: [1, 0],
      duration: 1600,
      delay: stagger(110, { start: 500 }),
      ease: EASE_INOUT,
    });
    return () => { a.pause(); };
  }, [seen]);

  return (
    <Section className="if-final">
      <div className="if-final__inner">
        <div className="if-final__stage" ref={ref} data-r>
          <img
            className="if-final__plate"
            src="/iflow/spark.webp"
            alt=""
            aria-hidden="true"
            width={620}
            height={620}
            loading="lazy"
            decoding="async"
          />
          {SATELLITES.map((s, i) => {
            const deg = (i * 360) / SATELLITES.length - 90;
            return (
              <div key={s} data-arm className="if-final__arm" style={{ rotate: `${deg}deg` }}>
                <span className="if-final__sat" style={{ rotate: `${-deg}deg` }}>
                  {s}
                </span>
              </div>
            );
          })}
          <AICore size="min(58vw, 21rem)" particles={18} className="if-final__core" />
        </div>

        <div className="if-final__copy">
          <h2 className="if-h2" data-r>
            Ваш бизнес уже создаёт данные.
            <br />
            Пусть AI начнёт <span className="if-cy">ими управлять</span>.
          </h2>
          <div className="if-final__cta" data-r>
            <Link href="/register" className="if-btn if-btn--primary">
              Запустить IFlowCRM
              <ArrowRight />
            </Link>
            <Link href="/login" className="if-btn if-btn--ghost">
              Запросить демо
            </Link>
          </div>
        </div>
      </div>
    </Section>
  );
}
