"use client";

/**
 * The IFlowCRM mark, redrawn for the light theme: a satin-silver ring holding
 * the "i" stem, with the brand's cyan point sitting inside the ring. The mark
 * is the same geometry as the AI core the page is built around — the core is
 * simply the logo seen from very close.
 */
export function LogoMark({ size = 30, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      className={className}
      focusable="false"
    >
      <defs>
        <linearGradient id="if-ring" x1="5" y1="8" x2="27" y2="29" gradientUnits="userSpaceOnUse">
          <stop stopColor="#cbd5e1" />
          <stop offset="0.45" stopColor="#94a3b8" />
          <stop offset="1" stopColor="#cfd8e3" />
        </linearGradient>
        <linearGradient id="if-stem" x1="16" y1="12" x2="16" y2="25" gradientUnits="userSpaceOnUse">
          <stop stopColor="#111827" />
          <stop offset="1" stopColor="#374151" />
        </linearGradient>
      </defs>
      <circle cx="16" cy="18.6" r="10.4" stroke="url(#if-ring)" strokeWidth="3.6" />
      <circle cx="16" cy="18.6" r="13" stroke="rgba(148,163,184,.22)" strokeWidth="1" />
      <rect x="14.55" y="13.1" width="2.9" height="11" rx="1.45" fill="url(#if-stem)" />
      <circle cx="16" cy="4.4" r="3.15" fill="#94a3b8" />
      <circle className="if-logo-dot" cx="21.9" cy="12.2" r="2" fill="#27bceb" />
    </svg>
  );
}

export function Logo({ size = 30 }: { size?: number }) {
  return (
    <span className="if-logo">
      <LogoMark size={size} />
      <span className="if-logo__type">
        <b>IFlow</b>
        <i>CRM</i>
      </span>
    </span>
  );
}
