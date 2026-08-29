import Link from "next/link";
import { WORKSPACE_NAV } from "./navigation";

export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 40" aria-hidden="true" className={className}>
      <rect width="40" height="40" rx="11" fill="var(--solid)" />
      <g
        fill="none"
        stroke="var(--solid-fg)"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M15.5 15 11 20l4.5 5" />
        <path d="M24.5 15 29 20l-4.5 5" />
        <path d="M22 13.5 18 26.5" />
      </g>
    </svg>
  );
}

/** Wordmark plus the mark, linking back to the first workspace tab. */
export function Brand({ className = "" }: { className?: string }) {
  return (
    <Link
      href={WORKSPACE_NAV[0].href}
      aria-label="onAIcode"
      className={`flex items-center gap-3 ${className}`}
    >
      <BrandMark className="h-10 w-10 shrink-0 lg:h-[46px] lg:w-[46px]" />
      <span className="hidden min-w-0 flex-col leading-tight lg:flex">
        <b className="truncate text-[19px] font-extrabold tracking-tight text-heading">
          on<span className="text-accent">AI</span>code
        </b>
        <small className="truncate text-[12px] text-muted">AI Sales Workspace</small>
      </span>
    </Link>
  );
}
