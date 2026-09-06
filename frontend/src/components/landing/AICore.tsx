"use client";

import { useEffect, useRef } from "react";
import { animate, createDrawable, stagger } from "animejs";
import { EASE_OUT, INOUT_2, OUT_3, OUT_4, motionEnabled, usePointerField } from "./motion";

type Props = {
  /** Any CSS length. The whole composition scales from this one value. */
  size?: string;
  /** Orbiting dots. `0` renders no canvas at all. */
  particles?: number;
  /** Delay before the core assembles, in ms. The hero sequences this. */
  delay?: number;
  /** Follow the cursor. Desktop hero only; the repeated cores stay still. */
  pointer?: boolean;
  className?: string;
};

const NODES = [
  { r: 158, a: -68 },
  { r: 158, a: 122 },
  { r: 186, a: 18 },
  { r: 186, a: 168 },
  { r: 186, a: 262 },
  { r: 209, a: 74 },
  { r: 209, a: 214 },
  { r: 209, a: 318 },
];

const polar = (r: number, deg: number) => {
  const rad = (deg * Math.PI) / 180;
  return { x: 220 + Math.cos(rad) * r, y: 220 + Math.sin(rad) * r };
};

/**
 * The AI core: the page's single recurring object. A satin ring assembly from
 * the brand renders sits inside procedurally drawn orbits, so the geometry can
 * react to scroll and cursor while keeping the rendered material intact.
 */
export function AICore({ size = "min(46vw, 30rem)", particles = 34, delay = 0, pointer = false, className }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  usePointerField(root, pointer);

  // Assembly: spark, then the core body, then the orbits draw themselves in.
  useEffect(() => {
    const el = root.current;
    if (!el || !motionEnabled()) return;

    const spark = el.querySelector<HTMLElement>("[data-core-spark]");
    const body = el.querySelector<HTMLElement>("[data-core-body]");
    const strokes = createDrawable(el.querySelectorAll<SVGPathElement>("[data-draw]"));
    const dots = el.querySelectorAll<SVGCircleElement>("[data-core-node]");

    const running = [
      animate(spark!, {
        opacity: [0, 1],
        scale: [0, 1],
        duration: 720,
        delay,
        ease: OUT_4,
      }),
      animate(body!, {
        opacity: [0, 1],
        scale: [0.9, 1],
        duration: 1500,
        delay: delay + 260,
        ease: EASE_OUT,
      }),
      animate(strokes, {
        draw: ["0 0", "0 1"],
        duration: 1500,
        delay: stagger(130, { start: delay + 420 }),
        ease: INOUT_2,
      }),
      animate(dots, {
        opacity: [0, 1],
        scale: [0, 1],
        duration: 620,
        delay: stagger(70, { start: delay + 900 }),
        ease: OUT_3,
      }),
    ];

    return () => running.forEach((a) => a.pause());
  }, [delay]);

  // Orbiting particle field. One rAF loop, paused whenever it leaves the
  // viewport, and skipped entirely when the caller asks for none.
  useEffect(() => {
    const cv = canvas.current;
    const el = root.current;
    if (!cv || !el || !particles || !motionEnabled()) return;

    const ctx = cv.getContext("2d", { alpha: true });
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let w = 0;
    let h = 0;
    let frame = 0;
    let alive = true;

    const resize = () => {
      const r = cv.getBoundingClientRect();
      w = r.width;
      h = r.height;
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();

    const seeds = Array.from({ length: particles }, (_, i) => ({
      a: Math.random() * Math.PI * 2,
      r: 0.36 + Math.random() * 0.26,
      // Alternating direction reads as concentric orbits rather than a swarm.
      s: (0.00016 + Math.random() * 0.00042) * (i % 3 === 0 ? -1 : 1),
      w: 0.004 + Math.random() * 0.012,
      p: Math.random() * Math.PI * 2,
      size: 0.7 + Math.random() * 1.5,
      cyan: i % 4 === 0,
    }));

    const draw = (t: number) => {
      if (!alive) return;
      ctx.clearRect(0, 0, w, h);
      const cx = w / 2;
      const cy = h / 2;
      const half = Math.min(w, h) / 2;
      const px = parseFloat(getComputedStyle(el).getPropertyValue("--if-px")) || 0;
      const py = parseFloat(getComputedStyle(el).getPropertyValue("--if-py")) || 0;

      for (const s of seeds) {
        const a = s.a + t * s.s;
        const r = half * (s.r + Math.sin(t * 0.0006 + s.p) * s.w);
        // Particles nearest the cursor drift a little further than the core.
        const x = cx + Math.cos(a) * r + px * 14 * s.r;
        const y = cy + Math.sin(a) * r + py * 11 * s.r;
        const fade = 0.28 + 0.42 * (0.5 + 0.5 * Math.sin(t * 0.001 + s.p));
        ctx.beginPath();
        ctx.arc(x, y, s.size, 0, Math.PI * 2);
        ctx.fillStyle = s.cyan ? `rgba(39,188,235,${fade})` : `rgba(148,163,184,${fade * 0.72})`;
        ctx.fill();
      }
      frame = requestAnimationFrame(draw);
    };

    const io = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !frame) {
        frame = requestAnimationFrame(draw);
      } else if (!entry.isIntersecting && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    });
    io.observe(cv);

    const ro = new ResizeObserver(resize);
    ro.observe(cv);

    return () => {
      alive = false;
      io.disconnect();
      ro.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [particles]);

  return (
    <div ref={root} className={`if-core${className ? ` ${className}` : ""}`} style={{ "--if-core-size": size } as React.CSSProperties}>
      <span className="if-core__halo" aria-hidden="true" />

      <div className="if-core__field" aria-hidden="true">
        {particles > 0 && <canvas ref={canvas} className="if-core__canvas" />}

        <svg className="if-core__orbits" viewBox="0 0 440 440" fill="none" aria-hidden="true">
          <g className="if-orbit if-orbit--a">
            <circle data-draw cx="220" cy="220" r="209" stroke="rgba(148,163,184,.32)" strokeWidth="1" />
            <circle
              data-draw
              cx="220"
              cy="220"
              r="186"
              stroke="rgba(39,188,235,.30)"
              strokeWidth="1"
              strokeDasharray="2 9"
            />
          </g>
          <g className="if-orbit if-orbit--b">
            <ellipse
              data-draw
              cx="220"
              cy="220"
              rx="209"
              ry="150"
              stroke="rgba(148,163,184,.24)"
              strokeWidth="1"
            />
          </g>
          <g className="if-orbit if-orbit--c">
            <circle data-draw cx="220" cy="220" r="158" stroke="rgba(148,163,184,.4)" strokeWidth="1" />
            {NODES.map((n, i) => {
              const p = polar(n.r, n.a);
              return (
                <circle
                  key={i}
                  data-core-node
                  cx={p.x}
                  cy={p.y}
                  r={i % 3 === 0 ? 3.4 : 2.2}
                  fill={i % 3 === 0 ? "#27bceb" : "#94a3b8"}
                  style={{ transformOrigin: `${p.x}px ${p.y}px` }}
                />
              );
            })}
          </g>
        </svg>

        <img
          data-core-body
          className="if-core__body"
          src="/iflow/core.webp"
          alt=""
          width={760}
          height={760}
          decoding="async"
          loading="lazy"
        />
        <span data-core-spark className="if-core__spark" />
      </div>
    </div>
  );
}
