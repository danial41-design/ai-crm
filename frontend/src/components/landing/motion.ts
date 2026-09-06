"use client";

/**
 * Shared motion primitives for the IFlowCRM landing page.
 *
 * Three rules the whole page inherits from here:
 *  - motion is opt-in. `html.iflow-motion` is only present when JS is running
 *    and the visitor has not asked for reduced motion, so every helper degrades
 *    to "already in its final state".
 *  - work happens once. Reveals disconnect their observer after firing.
 *  - the pointer never triggers React. It writes CSS custom properties.
 */

import { animate, cubicBezier, eases, stagger, utils } from "animejs";
import { useEffect, useRef, useState, type RefObject } from "react";

/**
 * Easing vocabulary. anime v4 takes easing *functions*, not strings, so every
 * curve the page uses is built once here and shared — which also keeps the
 * motion language to a handful of deliberate options.
 */
export const EASE_OUT = cubicBezier(0.16, 1, 0.3, 1);
export const EASE_INOUT = cubicBezier(0.65, 0, 0.35, 1);
export const OUT_2 = eases.out(2);
export const OUT_3 = eases.out(3);
export const OUT_4 = eases.out(4);
export const IN_2 = eases.in(2);
export const INOUT_2 = eases.inOut(2);
export const INOUT_3 = eases.inOut(3);
export const LINEAR = eases.linear;

/** True when ambient animation is welcome. Safe to call during render. */
export function motionEnabled(): boolean {
  if (typeof document === "undefined") return false;
  return document.documentElement.classList.contains("iflow-motion");
}

type InViewOptions = { threshold?: number; rootMargin?: string; once?: boolean };

/** Fires when `ref` scrolls into view. Used to start section timelines. */
export function useInView<T extends Element>(
  ref: RefObject<T | null>,
  { threshold = 0.2, rootMargin = "0px 0px -12% 0px", once = true }: InViewOptions = {},
): boolean {
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setSeen(true);
          if (once) io.disconnect();
        } else if (!once) {
          setSeen(false);
        }
      },
      { threshold, rootMargin },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [ref, threshold, rootMargin, once]);
  return seen;
}

/**
 * Staggers every `[data-r]` descendant into place the first time the section
 * is seen. `data-r` may carry a number to shift an element's slot in the
 * stagger, which is how a section's visual can land before or after its copy.
 */
export function useReveal<T extends Element>(
  ref: RefObject<T | null>,
  { delay = 0, distance = 22, step = 70 }: { delay?: number; distance?: number; step?: number } = {},
) {
  useEffect(() => {
    const el = ref.current;
    if (!el || !motionEnabled()) return;

    const targets = Array.from(el.querySelectorAll<HTMLElement>("[data-r]"));
    if (!targets.length) return;

    let animation: ReturnType<typeof animate> | null = null;
    const run = () => {
      animation = animate(targets, {
        opacity: [0, 1],
        translateY: [distance, 0],
        duration: 820,
        delay: stagger(step, {
          start: delay,
          // An explicit `data-r` index lets a section reorder its own cascade.
          from: 0,
        }),
        ease: EASE_OUT,
        // The inline styles anime leaves behind are the final state. Clearing
        // them would fall back to the stylesheet, where [data-r] is opacity 0.
      });
    };

    const io = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        io.disconnect();
        run();
      },
      { threshold: 0.15, rootMargin: "0px 0px -10% 0px" },
    );
    io.observe(el);

    return () => {
      io.disconnect();
      animation?.pause();
    };
  }, [ref, delay, distance, step]);
}

/**
 * Very small pointer field. Writes `--if-px` / `--if-py` in the -1..1 range on
 * the target; consumers decide how many pixels that is worth. Damped towards
 * the cursor on a single rAF loop so several layers stay in phase.
 */
export function usePointerField<T extends HTMLElement>(ref: RefObject<T | null>, enabled = true) {
  const raf = useRef(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || !enabled || !motionEnabled()) return;

    let tx = 0;
    let ty = 0;
    let x = 0;
    let y = 0;
    let idle = true;

    const onMove = (event: PointerEvent) => {
      const r = el.getBoundingClientRect();
      tx = utils.clamp(((event.clientX - (r.left + r.width / 2)) / (r.width / 2)) * 1, -1, 1);
      ty = utils.clamp(((event.clientY - (r.top + r.height / 2)) / (r.height / 2)) * 1, -1, 1);
      if (idle) {
        idle = false;
        raf.current = requestAnimationFrame(tick);
      }
    };
    const onLeave = () => {
      tx = 0;
      ty = 0;
    };
    const tick = () => {
      x += (tx - x) * 0.08;
      y += (ty - y) * 0.08;
      el.style.setProperty("--if-px", x.toFixed(4));
      el.style.setProperty("--if-py", y.toFixed(4));
      if (Math.abs(tx - x) < 0.0015 && Math.abs(ty - y) < 0.0015 && tx === 0 && ty === 0) {
        idle = true;
        return;
      }
      raf.current = requestAnimationFrame(tick);
    };

    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("pointerleave", onLeave);
    return () => {
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerleave", onLeave);
      cancelAnimationFrame(raf.current);
    };
  }, [ref, enabled]);
}

/**
 * Counts from whatever is on screen to `target`. The initial value is the
 * target itself, so server render, no-JS and reduced motion all show the real
 * number — the animation is the only thing that is optional.
 */
export function useCountUp(target: number, seen: boolean, duration = 1100): number {
  const [value, setValue] = useState(target);
  const shown = useRef(target);

  useEffect(() => {
    if (!seen || !motionEnabled()) return;
    const state = { n: shown.current };
    const a = animate(state, {
      n: target,
      duration,
      ease: EASE_OUT,
      onUpdate: () => {
        shown.current = state.n;
        setValue(Math.round(state.n));
      },
    });
    return () => { a.pause(); };
  }, [target, seen, duration]);

  return value;
}
