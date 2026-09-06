"use client";

import { Section } from "./Section";

const STACK = ["FastAPI", "PostgreSQL", "pgvector", "Redis", "Celery", "Next.js", "Docker"];

/** Section 10 — engineering credibility in one line, not a selling point. */
export function TechStack() {
  return (
    <Section className="if-tech">
      <div className="if-tech__row" data-r>
        <p className="if-label if-tech__label">Под капотом</p>
        <ul className="if-tech__list">
          {STACK.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      </div>
    </Section>
  );
}
