"use client";

import { useEffect, useRef } from "react";
import { animate, createDrawable, createTimeline, stagger } from "animejs";
import { Section } from "./Section";
import { EASE_OUT, INOUT_2, motionEnabled, useInView } from "./motion";

/** Abstract document objects — geometry, not stock iconography. */
const DOCS = [
  { kind: "PDF", glyph: "lines" },
  { kind: "DOCX", glyph: "lines" },
  { kind: "XLSX", glyph: "grid" },
  { kind: "IMG", glyph: "frame" },
  { kind: "AUDIO", glyph: "wave" },
  { kind: "VIDEO", glyph: "play" },
] as const;

function Glyph({ kind }: { kind: (typeof DOCS)[number]["glyph"] }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden="true" className="if-doc__glyph">
      {kind === "lines" &&
        [8, 13, 18, 23].map((y, i) => (
          <rect key={y} x="7" y={y} width={i === 3 ? 12 : 18} height="2" rx="1" fill="currentColor" />
        ))}
      {kind === "grid" && (
        <>
          <rect x="7" y="8" width="18" height="16" rx="2" stroke="currentColor" strokeWidth="1.6" />
          <path d="M7 14h18M13 8v16M19 8v16" stroke="currentColor" strokeWidth="1.2" />
        </>
      )}
      {kind === "frame" && (
        <>
          <rect x="7" y="8" width="18" height="16" rx="2" stroke="currentColor" strokeWidth="1.6" />
          <path d="M7 20l5-5 4 4 3-3 6 6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </>
      )}
      {kind === "wave" &&
        [0, 1, 2, 3, 4, 5, 6].map((i) => (
          <rect
            key={i}
            x={6 + i * 3.2}
            y={16 - [4, 7, 3, 9, 5, 8, 3][i]}
            width="2"
            height={[8, 14, 6, 18, 10, 16, 6][i]}
            rx="1"
            fill="currentColor"
          />
        ))}
      {kind === "play" && (
        <>
          <rect x="6" y="9" width="20" height="14" rx="3" stroke="currentColor" strokeWidth="1.6" />
          <path d="M14 13l6 3-6 3z" fill="currentColor" />
        </>
      )}
    </svg>
  );
}

/**
 * Section 03 — retrieval. Company documents dissolve into particles, the
 * particles resolve into a knowledge layer, and the core answers from it.
 */
export function Knowledge() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { threshold: 0.25 });

  useEffect(() => {
    const el = ref.current;
    if (!el || !seen || !motionEnabled()) return;

    const tl = createTimeline({ defaults: { ease: EASE_OUT } });
    tl.add(el.querySelectorAll<HTMLElement>("[data-doc]"), {
      opacity: [0, 1],
      translateY: [18, 0],
      scale: [0.94, 1],
      duration: 700,
      delay: stagger(80),
    })
      .add(
        createDrawable(el.querySelectorAll<SVGPathElement>("[data-feed]")),
        { draw: ["0 0", "0 1"], duration: 1200, delay: stagger(70), ease: INOUT_2 },
        380,
      )
      .add(el.querySelector<HTMLElement>("[data-kb]")!, { opacity: [0, 1], scale: [0.9, 1], duration: 800 }, 900)
      .add(
        createDrawable(el.querySelectorAll<SVGPathElement>("[data-out]")),
        { draw: ["0 0", "0 1"], duration: 900, ease: INOUT_2 },
        1400,
      )
      .add(el.querySelector<HTMLElement>("[data-answer]")!, { opacity: [0, 1], translateY: [12, 0], duration: 760 }, 1700);

    // Once assembled, keep a slow packet running down the feed lines.
    const pulse = animate(el.querySelectorAll<SVGCircleElement>("[data-kpulse]"), {
      opacity: [0, 0.9, 0],
      translateY: [-52, 52],
      duration: 2600,
      delay: stagger(320),
      loop: true,
      ease: INOUT_2,
    });

    return () => {
      tl.pause();
      pulse.pause();
    };
  }, [seen]);

  return (
    <Section id="knowledge" labelledBy="if-kb-title" className="if-kb">
      <div className="if-kb__head if-head" data-r>
        <p className="if-eyebrow">База знаний · RAG</p>
        <h2 className="if-h2" id="if-kb-title">
          Ваши знания.
          <br />
          Его <span className="if-cy">контекст</span>.
        </h2>
        <p className="if-lead">
          Загрузите регламенты, прайс-листы, договоры, каталоги и документы. IFlowCRM использует
          знания вашей компании, чтобы давать точные и контролируемые ответы.
        </p>
      </div>

      <div className="if-kb__stage" ref={ref} data-r>
        <img className="if-kb__plate" src="/iflow/knowledge.webp" alt="" aria-hidden="true" width={1180} height={659} loading="lazy" decoding="async" />

        <ul className="if-kb__docs">
          {DOCS.map((d) => (
            <li key={d.kind} data-doc className="if-doc">
              <Glyph kind={d.glyph} />
              <span className="if-doc__kind if-mono">{d.kind}</span>
            </li>
          ))}
        </ul>

        <svg className="if-kb__wires" viewBox="0 0 1000 140" fill="none" aria-hidden="true" preserveAspectRatio="none">
          {[80, 264, 448, 632, 816, 940].map((x) => (
            <g key={x}>
              <path
                data-feed
                d={`M${x} 0 C ${x} 78, 500 58, 500 138`}
                stroke="var(--if-hairline-strong)"
                strokeWidth="1.2"
              />
              <circle data-kpulse cx={x} cy="66" r="2.6" fill="#27bceb" opacity="0" />
            </g>
          ))}
        </svg>

        <div data-kb className="if-kb__node">
          <span className="if-kb__node-dot" aria-hidden="true" />
          <b>Knowledge</b>
          <i>pgvector · чанки · цитаты</i>
        </div>

        <svg className="if-kb__out" viewBox="0 0 2 60" preserveAspectRatio="none" aria-hidden="true">
          <path data-out d="M1 0 L1 60" stroke="var(--if-cyan-line)" strokeWidth="2" />
        </svg>

        <div data-answer className="if-kb__answer if-card">
          <p className="if-label">Ответ клиенту</p>
          <p className="if-kb__answer-text">
            «Да, эта позиция есть на складе. По вашему объёму действует цена из прайса от 1 марта —
            отправляю спецификацию.»
          </p>
          <p className="if-kb__answer-src">
            <span className="if-chip if-chip--on">
              <span className="if-chip__dot" />
              Прайс-лист · стр. 4
            </span>
            <span className="if-chip">
              <span className="if-chip__dot" />
              Регламент отгрузки
            </span>
          </p>
        </div>
      </div>
    </Section>
  );
}
