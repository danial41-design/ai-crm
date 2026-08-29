/**
 * Channel handles as chips that open the real conversation.
 *
 * Stroke-drawn rather than brand-filled so they sit in the same visual language as the
 * lucide icons used everywhere else, and so they inherit the theme's colours.
 */

export type ChannelHandles = {
  phone?: string | null;
  whatsapp?: string | null;
  telegram?: string | null;
  instagram?: string | null;
};

type ChannelKind = "whatsapp" | "telegram" | "instagram";

const ICONS: Record<ChannelKind, React.ReactNode> = {
  whatsapp: (
    <>
      <path d="M20 11.5a8 8 0 0 1-11.8 7L4 20l1.5-4.1A8 8 0 1 1 20 11.5Z" />
      <path d="M9.2 8.6c.7 2 2.1 3.4 4.1 4.1" />
    </>
  ),
  instagram: (
    <>
      <rect x="4" y="4" width="16" height="16" rx="5" />
      <circle cx="12" cy="12" r="3.2" />
      <circle cx="17.2" cy="6.8" r="0.8" />
    </>
  ),
  telegram: (
    <>
      <path d="M21 5 3 11.5l5 1.8L18.5 7.5 10 15.2l-.3 4 2.6-2.6L18 20z" />
    </>
  ),
};

function digits(value: string): string {
  return value.replace(/\D/g, "");
}

/** Empty string means "no usable link", which is how a chip decides to be plain text. */
function href(kind: ChannelKind, raw: string): string {
  const value = raw.trim();
  if (!value) return "";
  if (kind === "whatsapp") {
    const number = digits(value);
    return number ? `https://wa.me/${number}` : "";
  }
  if (kind === "telegram") {
    const handle = value.replace(/^@/, "");
    return handle ? `https://t.me/${encodeURIComponent(handle)}` : "";
  }
  if (/^https?:\/\//i.test(value)) return value;
  const handle = value
    .replace(/^@/, "")
    .replace(/^(www\.)?instagram\.com\//i, "")
    .replace(/^\/+|\/+$/g, "")
    .split(/[?#]/)[0];
  return handle ? `https://www.instagram.com/${encodeURIComponent(handle)}/` : "";
}

function label(kind: ChannelKind, raw: string): string {
  return kind === "whatsapp" ? raw.trim() : raw.trim().replace(/^@/, "");
}

const CHANNEL_NAMES: Record<ChannelKind, string> = {
  whatsapp: "WhatsApp",
  telegram: "Telegram",
  instagram: "Instagram",
};

function ChannelChip({ kind, value }: { kind: ChannelKind; value: string }) {
  const target = href(kind, value);
  // The visible text is just a handle; without this the link announces a bare phone
  // number and never says which app it opens.
  const described = `${CHANNEL_NAMES[kind]}: ${label(kind, value)}`;
  const content = (
    <>
      <svg
        viewBox="0 0 24 24"
        aria-hidden="true"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="h-3.5 w-3.5 shrink-0"
      >
        {ICONS[kind]}
      </svg>
      <span className="max-w-[80px] truncate">{label(kind, value)}</span>
    </>
  );
  const className =
    "inline-flex min-w-0 max-w-full items-center gap-1 rounded-full border border-line bg-subtle px-2 py-0.5 text-[11px] text-muted";

  if (!target) {
    return (
      <span className={className} title={described} aria-label={described}>
        {content}
      </span>
    );
  }
  return (
    <a
      href={target}
      target="_blank"
      rel="noopener noreferrer"
      // The card itself opens the drawer; a chip must not do both.
      onClick={(event) => event.stopPropagation()}
      title={described}
      aria-label={described}
      className={`${className} transition-colors hover:border-line-strong hover:text-fg`}
    >
      {content}
    </a>
  );
}

export function ChannelChips({
  contact,
  className = "",
}: {
  contact: ChannelHandles | null | undefined;
  className?: string;
}) {
  if (!contact) return null;
  const whatsapp = (contact.whatsapp ?? "").trim();
  const phone = (contact.phone ?? "").trim();
  const entries: Array<[ChannelKind, string]> = [];

  if (whatsapp) entries.push(["whatsapp", whatsapp]);
  else if (phone) entries.push(["whatsapp", phone]);
  if ((contact.telegram ?? "").trim()) entries.push(["telegram", contact.telegram!.trim()]);
  if ((contact.instagram ?? "").trim()) entries.push(["instagram", contact.instagram!.trim()]);

  if (entries.length === 0) return null;
  return (
    <div className={`flex flex-wrap items-center gap-1 ${className}`}>
      {entries.map(([kind, value]) => (
        <ChannelChip key={kind} kind={kind} value={value} />
      ))}
    </div>
  );
}
