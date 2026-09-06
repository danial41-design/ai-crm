"use client";

import { useRef, type ReactNode } from "react";
import { useReveal } from "./motion";

/**
 * Every storytelling block shares the same contract: a rhythm-consistent
 * band that staggers its `[data-r]` children in the first time it is seen.
 */
export function Section({
  id,
  children,
  mist = false,
  className,
  labelledBy,
}: {
  id?: string;
  children: ReactNode;
  mist?: boolean;
  className?: string;
  labelledBy?: string;
}) {
  const ref = useRef<HTMLElement>(null);
  useReveal(ref);

  return (
    <section
      id={id}
      ref={ref}
      aria-labelledby={labelledBy}
      className={`if-section${mist ? " if-section--mist" : ""}${className ? ` ${className}` : ""}`}
    >
      <div className="if-shell">{children}</div>
    </section>
  );
}
