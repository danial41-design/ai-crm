import Image from "next/image";
import Link from "next/link";
import { HOME_HREF } from "./navigation";

export function BrandMark({ className }: { className?: string }) {
  return (
    <Image
      src="/logo.png"
      alt="IFlow CRM"
      width={36}
      height={36}
      className={`shrink-0 object-contain ${className ?? "h-[32px] w-[32px]"}`}
      priority
    />
  );
}

/** Wordmark plus the mark, linking back to the workspace home. */
export function Brand({
  compact = false,
  className = "",
  onNavigate,
}: {
  compact?: boolean;
  className?: string;
  onNavigate?: () => void;
}) {
  return (
    <Link
      href={HOME_HREF}
      onClick={onNavigate}
      aria-label="IFlow CRM"
      className={`flex items-center gap-2.5 rounded-[10px] transition-opacity hover:opacity-90 ${className}`}
    >
      <BrandMark className="h-[32px] w-[32px]" />
      {!compact && (
        <span className="flex min-w-0 flex-col leading-none">
          <b className="truncate text-[15px] font-semibold tracking-[-.02em] text-heading">
            IFlow <span className="text-solid">CRM</span>
          </b>
          <small className="mt-[3px] truncate text-[11px] font-normal text-faint">AI Sales Workspace</small>
        </span>
      )}
    </Link>
  );
}
