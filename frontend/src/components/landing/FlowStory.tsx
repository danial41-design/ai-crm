"use client";

import { useEffect, useRef } from "react";
import { animate, createDrawable, createTimeline, svg } from "animejs";
import { Section } from "./Section";
import { EASE_INOUT, IN_2, LINEAR, OUT_2, OUT_3, motionEnabled } from "./motion";

const STATIONS = [
  { x: 90, y: 215, label: "Сообщение", sub: "WhatsApp" },
  { x: 330, y: 95, label: "AI", sub: "разбор смысла" },
  { x: 570, y: 175, label: "Контакт", sub: "найден или создан" },
  { x: 810, y: 80, label: "Лид", sub: "квалифицирован" },
  { x: 1030, y: 190, label: "Воронка", sub: "этап обновлён" },
];

const PATH =
  "M90 215 C 200 215 220 95 330 95 C 440 95 460 175 570 175 C 680 175 700 80 810 80 C 920 80 940 190 1030 190";

const CYCLE = 5600;

/**
 * Section 01 — one inbound message, and the whole CRM moves.
 *
 * A cyan data packet runs the real SVG path; each station lights as the packet
 * reaches it, so the sequence is read from the motion rather than from a
 * numbered list.
 */
export function FlowStory() {
  const stage = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = stage.current;
    if (!el || !motionEnabled()) return;

    const path = el.querySelector<SVGPathElement>("#if-flow-path");
    const packet = el.querySelector<SVGGElement>("[data-packet]");
    if (!path || !packet) return;

    let tl: ReturnType<typeof createTimeline> | null = null;
    let draw: ReturnType<typeof animate> | null = null;

    const start = () => {
      if (tl) return;
      // The line draws itself once, then the packet starts running it.
      draw = animate(createDrawable(path), {
        draw: ["0 0", "0 1"],
        duration: 1500,
        ease: EASE_INOUT,
      });

      const motion = svg.createMotionPath(path);
      tl = createTimeline({ loop: true, defaults: { ease: LINEAR } });
      tl.add(
        packet,
        { translateX: motion.translateX, translateY: motion.translateY, duration: CYCLE, ease: EASE_INOUT },
        900,
      );

      // Each station pulses as the packet arrives. The offsets follow the
      // eased traversal rather than a flat division of the duration.
      const arrival = [0.02, 0.26, 0.5, 0.74, 0.98];
      STATIONS.forEach((_, i) => {
        const node = el.querySelector<SVGCircleElement>(`[data-halo="${i}"]`);
        const chip = el.querySelector<HTMLElement>(`[data-chip="${i}"]`);
        const at = 900 + arrival[i] * CYCLE;
        if (node) tl!.add(node, { scale: [0.4, 2.4], opacity: [0.9, 0], duration: 1300, ease: OUT_3 }, at);
        if (chip) tl!.add(chip, { opacity: [0.45, 1], duration: 420, ease: OUT_2 }, at - 120);
        if (chip) tl!.add(chip, { opacity: [1, 0.45], duration: 900, ease: IN_2 }, at + 900);
      });
    };

    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) start();
        else tl?.pause();
        if (e.isIntersecting) tl?.resume();
      },
      { threshold: 0.25 },
    );
    io.observe(el);

    return () => {
      io.disconnect();
      tl?.pause();
      draw?.pause();
    };
  }, []);

  return (
    <Section id="flow" labelledBy="if-flow-title" className="if-flow">
      <div className="if-head" data-r>
        <p className="if-eyebrow">Секция 01</p>
        <h2 className="if-h2" id="if-flow-title">
          Одно сообщение.
          <br />
          Вся CRM <span className="if-cy">приходит в движение</span>.
        </h2>
        <p className="if-lead">
          Клиент пишет в WhatsApp. Дальше система работает сама: разбирает смысл, находит контакт,
          собирает лид и двигает его по воронке — без ручного ввода.
        </p>
      </div>

      <div className="if-flow__stage" ref={stage} data-r>
        <svg className="if-flow__svg" viewBox="0 0 1120 300" fill="none" role="img" aria-label="Путь сообщения: сообщение, AI, контакт, лид, воронка">
          <path
            id="if-flow-path"
            d={PATH}
            stroke="var(--if-hairline-strong)"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
          {STATIONS.map((s, i) => (
            <g key={s.label}>
              <circle
                data-halo={i}
                cx={s.x}
                cy={s.y}
                r="9"
                fill="none"
                stroke="#27bceb"
                strokeWidth="1.2"
                opacity="0"
                style={{ transformOrigin: `${s.x}px ${s.y}px` }}
              />
              <circle cx={s.x} cy={s.y} r="9" fill="#ffffff" stroke="var(--if-hairline-strong)" strokeWidth="1.5" />
              <circle cx={s.x} cy={s.y} r="3.2" fill={i === 1 ? "#27bceb" : "#94a3b8"} />
            </g>
          ))}
          <g data-packet>
            <circle r="16" fill="rgba(39,188,235,.12)" />
            <circle r="5" fill="#27bceb" />
          </g>
        </svg>

        <div className="if-flow__chips" aria-hidden="true">
          {STATIONS.map((s, i) => (
            <span
              key={s.label}
              data-chip={i}
              className="if-flow__chip"
              style={{ left: `${(s.x / 1120) * 100}%`, top: `${(s.y / 300) * 100}%` }}
            >
              <b>{s.label}</b>
              <i>{s.sub}</i>
            </span>
          ))}
        </div>
      </div>

      {/* Mobile reads the same sequence as a vertical thread. */}
      <ol className="if-flow__list" data-r>
        {STATIONS.map((s) => (
          <li key={s.label}>
            <span className="if-flow__bullet" aria-hidden="true" />
            <b>{s.label}</b>
            <i>{s.sub}</i>
          </li>
        ))}
      </ol>
    </Section>
  );
}
