"use client";

/* ==========================================================================
   The workspace control set.

   Small, unopinionated pieces. They exist so that a button in the toolbar, a
   button in a sheet footer and a button in a bulk bar are the same object at
   three sizes — the alternative is what this screen replaced: thirty hand-rolled
   className strings that had each drifted a pixel apart.
   ========================================================================== */

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

const BUTTON: Record<ButtonVariant, string> = {
  primary: "bg-solid text-solid-fg hover:bg-solid-hover active:brightness-95 shadow-panel",
  secondary: "border border-line bg-panel text-fg hover:bg-panel-hover active:bg-selected",
  ghost: "text-fg hover:bg-selected active:bg-panel-hover",
  danger: "border border-danger-border bg-panel text-danger hover:bg-danger-soft",
};

const SIZE = {
  sm: "h-[30px] gap-1.5 rounded-[9px] px-2.5 text-[12.5px]",
  md: "h-[34px] gap-2 rounded-[10px] px-3.5 text-[13px]",
  lg: "h-[42px] gap-2 rounded-[12px] px-4 text-[14px]",
} as const;

export function Button({
  variant = "secondary",
  size = "md",
  busy = false,
  className = "",
  children,
  ...rest
}: {
  variant?: ButtonVariant;
  size?: keyof typeof SIZE;
  busy?: boolean;
  children: React.ReactNode;
  /** React 19 passes `ref` as an ordinary prop; popovers anchor to it. */
  ref?: React.Ref<HTMLButtonElement>;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || busy}
      aria-busy={busy || undefined}
      className={`inline-flex shrink-0 select-none items-center justify-center font-medium tracking-[-.01em]
                  transition-[background-color,border-color,opacity,transform] duration-150
                  disabled:cursor-not-allowed disabled:opacity-45 ${SIZE[size]} ${BUTTON[variant]} ${className}`}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={`h-[15px] w-[15px] shrink-0 animate-spin ${className}`}>
      <circle cx="8" cy="8" r="6.4" fill="none" stroke="currentColor" strokeWidth="2" opacity=".22" />
      <path d="M8 1.6A6.4 6.4 0 0 1 14.4 8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

/* --- Identity ------------------------------------------------------------ */

const TINTS = [
  "bg-[#e8f0fe] text-[#1a5fb4] dark:bg-[#1a2f4a] dark:text-[#8fbaf5]",
  "bg-[#eaf7ec] text-[#1f6f38] dark:bg-[#1a3323] dark:text-[#79d694]",
  "bg-[#fdf0e6] text-[#96541c] dark:bg-[#3a2718] dark:text-[#e9ab73]",
  "bg-[#f2ecfb] text-[#5b3fa3] dark:bg-[#2a2340] dark:text-[#b9a2ef]",
  "bg-[#fdecef] text-[#a32741] dark:bg-[#3c1e26] dark:text-[#f0929f]",
  "bg-[#e6f4f6] text-[#166b78] dark:bg-[#153033] dark:text-[#79cdd9]",
];

/** Stable per-name tint: the same client keeps the same colour across reloads,
 *  which is what makes a list scannable without photographs.
 *
 *  `src` is for the records that do have one — an imported teacher carries the
 *  photo URL the other CRM hosts. Initials stay underneath it, so a URL that
 *  fails to load degrades to the tinted monogram rather than a broken image. */
export function Avatar({ name, size = 34, src }: { name: string; size?: number; src?: string | null }) {
  const clean = name.trim() || "?";
  const initials = clean
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toLocaleUpperCase("ru-RU");
  let hash = 0;
  for (let i = 0; i < clean.length; i += 1) hash = (hash * 31 + clean.charCodeAt(i)) % 997;

  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.38) }}
      className={`relative grid shrink-0 place-items-center overflow-hidden rounded-full font-semibold tracking-[-.02em] ${TINTS[hash % TINTS.length]}`}
    >
      {initials}
      {src && (
        /* Layered over the monogram rather than replacing it: a URL that 404s
           then shows the initials instead of a broken-image glyph. A plain
           `<img>` because the URL is an arbitrary external host from another
           CRM, and `next/image` only serves hosts configured up front. */
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          loading="lazy"
          className="absolute inset-0 h-full w-full object-cover"
          onError={(event) => {
            event.currentTarget.style.display = "none";
          }}
        />
      )}
    </span>
  );
}

/* --- Status -------------------------------------------------------------- */

export type PillTone = "neutral" | "info" | "success" | "warn" | "danger" | "quiet";

const PILL: Record<PillTone, string> = {
  neutral: "border-line bg-panel-subtle text-fg",
  info: "border-info-border bg-info-soft text-solid",
  success: "border-accent-border bg-accent-soft text-accent",
  warn: "border-warn-border bg-warn-soft text-warn",
  danger: "border-danger-border bg-danger-soft text-danger",
  quiet: "border-transparent bg-panel-subtle text-muted",
};

/** Deliberately low-contrast: a list of forty pills must not read as a warning
 *  light. Tone carries the meaning; a saturated fill would carry urgency. */
export function Pill({
  tone = "neutral",
  className = "",
  children,
  title,
}: {
  tone?: PillTone;
  className?: string;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex max-w-full items-center gap-1 truncate rounded-full border px-2 py-[2px]
                  text-[11px] font-medium leading-[16px] ${PILL[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

/* --- Form pieces --------------------------------------------------------- */

export const FIELD =
  "w-full rounded-[10px] border border-line bg-panel-subtle px-3 py-2 text-[13.5px] text-fg " +
  "outline-none transition-colors placeholder:text-faint focus:border-line-strong focus:bg-panel";

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 block text-[12px] font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11.5px] leading-snug text-faint">{hint}</span>}
    </label>
  );
}

/** A real checkbox with a drawn tick — `accent-color` cannot give the rounded
 *  square and the 150ms fill that make a selection feel deliberate. */
export function Checkbox({
  checked,
  indeterminate = false,
  onChange,
  label,
  className = "",
}: {
  checked: boolean;
  indeterminate?: boolean;
  onChange: (next: boolean) => void;
  label: string;
  className?: string;
}) {
  const on = checked || indeterminate;
  return (
    <span className={`relative inline-grid h-[18px] w-[18px] shrink-0 place-items-center ${className}`}>
      <input
        type="checkbox"
        checked={checked}
        aria-label={label}
        aria-checked={indeterminate ? "mixed" : checked}
        onChange={(event) => onChange(event.target.checked)}
        onClick={(event) => event.stopPropagation()}
        className="peer absolute inset-0 z-10 m-0 cursor-pointer opacity-0"
      />
      <span
        aria-hidden="true"
        className={`grid h-[18px] w-[18px] place-items-center rounded-[6px] border transition-all duration-150
                    peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2
                    peer-focus-visible:outline-[var(--solid)]
                    ${on ? "border-[color:var(--solid)] bg-solid text-solid-fg" : "border-line-strong bg-panel"}`}
      >
        {indeterminate ? (
          <svg viewBox="0 0 12 12" className="h-3 w-3" aria-hidden="true"><path d="M3 6h6" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" /></svg>
        ) : checked ? (
          <svg viewBox="0 0 12 12" className="h-3 w-3" aria-hidden="true"><path d="m2.6 6.3 2.2 2.3L9.4 3.7" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" /></svg>
        ) : null}
      </span>
    </span>
  );
}

/** iOS segmented control: one sliding indicator, not N coloured buttons. */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
  className = "",
}: {
  value: T;
  onChange: (next: T) => void;
  options: ReadonlyArray<{ value: T; label: string; icon?: React.ReactNode }>;
  label: string;
  className?: string;
}) {
  const index = Math.max(0, options.findIndex((option) => option.value === value));
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={`relative flex shrink-0 rounded-[10px] border border-line bg-panel-subtle p-[3px] ${className}`}
    >
      <span
        aria-hidden="true"
        style={{ width: `calc((100% - 6px) / ${options.length})`, transform: `translateX(${index * 100}%)` }}
        className="absolute inset-y-[3px] left-[3px] rounded-[7px] bg-panel shadow-panel transition-transform duration-200 ease-spring"
      />
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          onClick={() => onChange(option.value)}
          className={`relative z-10 flex h-[26px] flex-1 items-center justify-center gap-1.5 whitespace-nowrap
                      rounded-[7px] px-3 text-[12.5px] font-medium transition-colors
                      ${option.value === value ? "text-heading" : "text-muted hover:text-fg"}`}
        >
          {option.icon}
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <span aria-hidden="true" className={`ap-skeleton block rounded-[6px] ${className}`} />;
}
