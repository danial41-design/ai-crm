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
    <path d="M12.04 2C6.58 2 2.15 6.43 2.15 11.89c0 1.74.45 3.43 1.3 4.92l-1.38 5.05 5.17-1.36a9.89 9.89 0 0 0 4.8 1.22h.01c5.45 0 9.89-4.43 9.89-9.89A9.83 9.83 0 0 0 19.04 4.8 9.83 9.83 0 0 0 12.04 2Zm0 17.93h-.01a8.2 8.2 0 0 1-4.18-1.14l-.3-.18-3.07.81.82-2.99-.19-.31a8.16 8.16 0 0 1-1.26-4.36c0-4.51 3.68-8.19 8.2-8.19 2.19 0 4.24.85 5.79 2.4a8.15 8.15 0 0 1 2.4 5.8c-.01 4.52-3.68 8.2-8.2 8.2Zm4.49-6.14c-.25-.12-1.46-.72-1.69-.8-.23-.08-.4-.12-.56.12-.17.25-.65.8-.79.97-.15.16-.29.18-.54.06-.25-.12-1.04-.38-1.99-1.23-.74-.66-1.23-1.47-1.38-1.72-.14-.25-.02-.38.11-.5.11-.11.25-.29.37-.43.12-.15.16-.25.25-.42.08-.16.04-.31-.02-.43-.06-.12-.56-1.35-.77-1.85-.2-.49-.41-.42-.56-.43h-.48c-.16 0-.43.06-.66.31-.23.25-.87.85-.87 2.07s.89 2.4 1.01 2.56c.12.16 1.75 2.67 4.24 3.75.59.26 1.05.41 1.41.52.59.19 1.13.16 1.56.1.48-.07 1.46-.6 1.67-1.18.21-.58.21-1.07.15-1.18-.06-.1-.23-.16-.48-.29Z" />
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
        fill={kind === "whatsapp" ? "currentColor" : "none"}
        stroke={kind === "whatsapp" ? "none" : "currentColor"}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={`h-3.5 w-3.5 shrink-0 ${kind === "whatsapp" ? "text-[#25D366]" : ""}`}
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
