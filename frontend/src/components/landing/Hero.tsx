"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { animate, createDrawable, createTimeline, stagger } from "animejs";
import { ArrowRight, Play } from "./Icons";
import { EASE_OUT, INOUT_2, INOUT_3, OUT_3, OUT_4, motionEnabled, usePointerField } from "./motion";

const HEADLINE = [
  ["CRM, которая"],
  ["думает", " вместе"],
  ["с вашим бизнесом."],
] as const;

/** Orbit nodes, in the 440-unit space centred on the render's core. */
const NODES = [
  { r: 168, a: -74, big: true },
  { r: 168, a: 116 },
  { r: 196, a: 22, big: true },
  { r: 196, a: 163 },
  { r: 196, a: 256 },
  { r: 214, a: 68 },
  { r: 214, a: 208, big: true },
  { r: 214, a: 322 },
];

const polar = (r: number, deg: number) => {
  const rad = (deg * Math.PI) / 180;
  return { x: 220 + Math.cos(rad) * r, y: 220 + Math.sin(rad) * r };
};

/**
 * The hero. Three stacked layers: the rendered IFlowCRM ecosystem, a
 * procedurally drawn orbital system aligned to its core, and the anime.js
 * timeline that assembles both from a single cyan spark.
 */
export function Hero() {
  const section = useRef<HTMLElement>(null);
  const visual = useRef<HTMLDivElement>(null);

  usePointerField(visual, true);

  useEffect(() => {
    const root = section.current;
    if (!root || !motionEnabled()) return;

    const q = <T extends Element>(sel: string) => Array.from(root.querySelectorAll<T>(sel));
    const tl = createTimeline({ defaults: { ease: EASE_OUT } });

    // The storyboard beats, compressed to the point where the hero image is
    // painted early enough to be a healthy LCP: spark, core, headline, copy,
    // calls to action — the same order, roughly 25% tighter.
    // 0.25s — a single point of cyan light in an empty white room.
    tl.add(
      root.querySelector<HTMLElement>("[data-spark]")!,
      { opacity: [0, 1], scale: [0, 1], duration: 620, ease: OUT_4 },
      250,
    )
      // 0.48s — the core resolves out of the light.
      .add(
        root.querySelector<HTMLElement>("[data-plate]")!,
        { opacity: [0, 1], scale: [1.05, 1], duration: 1150 },
        480,
      )
      .add(
        createDrawable(q<SVGGeometryElement>("[data-draw]")),
        { draw: ["0 0", "0 1"], duration: 1400, delay: stagger(120), ease: INOUT_2 },
        560,
      )
      // 0.92s — the headline, line by line, from behind its own baseline.
      .add(
        root.querySelector<HTMLElement>("[data-hero-eyebrow]")!,
        { opacity: [0, 1], translateY: [10, 0], duration: 620 },
        820,
      )
      .add(
        q<HTMLElement>(".if-hero__line"),
        { opacity: [0, 1], translateY: ["108%", "0%"], duration: 880, delay: stagger(85) },
        920,
      )
      // 1.35s — supporting copy. 1.65s — the calls to action.
      .add(root.querySelector<HTMLElement>("[data-hero-lead]")!, { opacity: [0, 1], translateY: [16, 0], duration: 720 }, 1350)
      .add(q<HTMLElement>("[data-hero-cta]"), { opacity: [0, 1], translateY: [14, 0], duration: 640, delay: stagger(80) }, 1650)
      .add(q<SVGCircleElement>("[data-node]"), { opacity: [0, 1], scale: [0, 1], duration: 560, delay: stagger(70), ease: OUT_3 }, 1150)
      .add(root.querySelector<HTMLElement>("[data-hero-meta]")!, { opacity: [0, 1], duration: 800 }, 1900);

    // The logo's cyan point acknowledges the load, once.
    const dot = document.querySelector<SVGCircleElement>(".if-logo-dot");
    const pulse = dot
      ? animate(dot, { scale: [1, 1.85, 1], duration: 1200, delay: 700, ease: INOUT_3 })
      : null;

    return () => {
      tl.pause();
      pulse?.pause();
    };
  }, []);

  return (
    <section ref={section} className="if-hero" aria-labelledby="if-hero-title">
      <div className="if-grid-bg" aria-hidden="true" />

      <div className="if-shell if-hero__inner">
        <div className="if-hero__copy">
          <p className="if-eyebrow" data-hero-eyebrow>
            Universal AI-First CRM
          </p>

          <h1 className="if-h1 if-hero__title" id="if-hero-title">
            {HEADLINE.map((line, i) => (
              <span key={i} className="if-hero__mask">
                <span className="if-hero__line">
                  {line.map((part, j) =>
                    part === "думает" ? (
                      <em key={j} className="if-cy">
                        {part}
                      </em>
                    ) : (
                      <span key={j}>{part}</span>
                    ),
                  )}
                </span>
              </span>
            ))}
          </h1>

          <p className="if-lead if-hero__lead" data-hero-lead>
            IFlowCRM ведёт диалоги, квалифицирует лиды, использует знания компании и управляет
            сделками — от первого сообщения до результата.
          </p>

          <div className="if-hero__cta">
            <Link href="/register" className="if-btn if-btn--primary" data-hero-cta>
              Попробовать IFlowCRM
              <ArrowRight />
            </Link>
            <a href="#flow" className="if-btn if-btn--ghost" data-hero-cta>
              <Play />
              Посмотреть, как это работает
            </a>
          </div>

          <p className="if-hero__meta" data-hero-meta>
            <span>WhatsApp / WAHA</span>
            <i aria-hidden="true" />
            <span>База знаний и RAG</span>
            <i aria-hidden="true" />
            <span>Human-in-the-Loop</span>
          </p>
        </div>

        <div className="if-hero__stage">
          <div ref={visual} className="if-hero__visual">
            <span className="if-glow if-hero__glow" aria-hidden="true" />

            <img
              data-plate
              className="if-hero__plate"
              src="/iflow/hero.webp"
              srcSet="/iflow/hero-sm.webp 720w, /iflow/hero.webp 1360w"
              sizes="(max-width: 900px) 92vw, 46vw"
              alt="Экосистема IFlowCRM: AI-ядро, каналы связи, база знаний и CRM-объекты, соединённые потоками данных"
              width={1360}
              height={1153}
              fetchPriority="high"
              decoding="async"
            />

            <div className="if-hero__rig" aria-hidden="true">
              <svg className="if-hero__orbits" viewBox="0 0 440 440" fill="none">
                <g className="if-orbit if-orbit--a">
                  <circle data-draw cx="220" cy="220" r="214" stroke="rgba(148,163,184,.34)" strokeWidth="1" />
                </g>
                <g className="if-orbit if-orbit--b">
                  <circle
                    data-draw
                    cx="220"
                    cy="220"
                    r="196"
                    stroke="rgba(39,188,235,.34)"
                    strokeWidth="1.1"
                    strokeDasharray="2 10"
                  />
                </g>
                <g className="if-orbit if-orbit--c">
                  <ellipse data-draw cx="220" cy="220" rx="214" ry="146" stroke="rgba(148,163,184,.26)" strokeWidth="1" />
                  {NODES.map((n, i) => {
                    const p = polar(n.r, n.a);
                    return (
                      <circle
                        key={i}
                        data-node
                        cx={p.x}
                        cy={p.y}
                        r={n.big ? 3.6 : 2.3}
                        fill={n.big ? "#27bceb" : "#94a3b8"}
                        style={{ transformOrigin: `${p.x}px ${p.y}px` }}
                      />
                    );
                  })}
                </g>
              </svg>
              <span data-spark className="if-hero__spark" />
            </div>
          </div>
        </div>
      </div>

      <a className="if-hero__scroll" href="#flow">
        <span className="if-sr">К разделам</span>
        <i aria-hidden="true" />
      </a>
    </section>
  );
}
