"use client";

import Link from "next/link";
import { LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { logout } from "@/lib/api";
import { Brand } from "./brand";
import { visibleNav, workspaceNav, type WorkspaceProfile } from "./navigation";
import { useSession } from "./session";

/**
 * The navigation list itself, rendered in two shapes by one implementation:
 * `full` for the desktop rail and the phone drawer, `compact` for the tablet
 * icon rail. Keeping it in one component is what stops the three from drifting.
 */
export function NavRail({
  compact = false,
  pathname,
  needsReply,
  profile,
  onOpenAI,
  onNavigate,
}: {
  compact?: boolean;
  pathname: string;
  needsReply: number;
  profile: WorkspaceProfile;
  onOpenAI: () => void;
  /** Closes the drawer after a tap. No-op on desktop. */
  onNavigate?: () => void;
}) {
  const { menu } = useSession();
  const router = useRouter();

  const base = compact
    ? "relative mx-auto flex h-11 w-11 items-center justify-center rounded-[10px]"
    : "relative flex h-9 w-full items-center gap-2.5 rounded-[8px] px-2.5 text-left";

  return (
    <>
      <div
        className={`flex h-[60px] md:h-[64px] shrink-0 items-center border-b border-line ${
          compact ? "justify-center px-2" : "px-3.5"
        }`}
      >
        <Brand compact={compact} onNavigate={onNavigate} />
      </div>

      <nav
        aria-label="Основная навигация"
        className={`min-h-0 flex-1 overflow-y-auto overscroll-contain py-3 ${
          compact ? "space-y-0.5 px-2" : "space-y-[1px] px-2.5"
        }`}
      >
        {visibleNav(workspaceNav(profile), menu).map((route) => {
          const active = Boolean(route.href) && pathname.startsWith(route.href!);
          const tone = active
            ? "bg-selected text-heading"
            : "text-fg/85 hover:bg-selected hover:text-heading";
          const label = (
            <span className={`min-w-0 flex-1 truncate text-[13.5px] ${active ? "font-semibold" : "font-normal"}`}>
              {route.label}
            </span>
          );
          const counter =
            route.badge === "messages" && needsReply > 0 ? (
              <span
                aria-label={`Нужен ответ: ${needsReply}`}
                className={`grid min-w-[18px] place-items-center rounded-full bg-danger px-1 text-[10px] font-semibold leading-[17px] text-white
                            ${compact ? "absolute right-1 top-1" : "shrink-0"}`}
              >
                {needsReply > 99 ? "99+" : needsReply}
              </span>
            ) : null;

          // Not built yet: present so the structure is honest about what the CRM
          // will hold, inert so nobody clicks through to a 404.
          if (route.soon) {
            return (
              <span
                key={route.key}
                aria-disabled="true"
                title={`«${route.label}» — раздел ещё не подключён`}
                className={`${base} cursor-default text-muted opacity-45`}
              >
                <route.icon size={18} className="shrink-0" strokeWidth={1.8} />
                {!compact && (
                  <>
                    <span className="min-w-0 flex-1 truncate text-[13.5px]">{route.label}</span>
                    <span className="shrink-0 rounded-full bg-panel-subtle px-1.5 text-[10px] leading-[15px] text-faint">
                      {route.soon}
                    </span>
                  </>
                )}
              </span>
            );
          }

          if (route.action === "ai") {
            return (
              <button
                key={route.key}
                type="button"
                title={compact ? route.label : undefined}
                onClick={() => {
                  onNavigate?.();
                  onOpenAI();
                }}
                className={`${base} ${tone} transition-colors`}
              >
                <route.icon size={18} className="shrink-0 text-solid" strokeWidth={1.8} />
                {!compact && label}
              </button>
            );
          }

          return (
            <Link
              key={route.key}
              href={route.href!}
              onClick={onNavigate}
              title={compact ? route.label : undefined}
              aria-current={active ? "page" : undefined}
              className={`${base} ${tone} transition-colors`}
            >
              <route.icon size={18} className="shrink-0" strokeWidth={1.8} />
              {!compact && label}
              {counter}
            </Link>
          );
        })}
      </nav>

      <div className={`shrink-0 border-t border-line p-2.5 ${compact ? "flex justify-center" : "px-2.5"}`}>
        <button
          type="button"
          onClick={() => {
            onNavigate?.();
            logout(router);
          }}
          title="Выйти из кабинета"
          className={`${base} text-muted transition-colors hover:bg-danger-soft hover:text-danger`}
        >
          <LogOut size={18} className="shrink-0" strokeWidth={1.8} />
          {!compact && <span className="text-[13.5px]">Выйти</span>}
        </button>
      </div>
    </>
  );
}
