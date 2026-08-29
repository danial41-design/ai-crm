"use client";

import { LogOut } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, logout } from "@/lib/api";
import type { MessageThread } from "@/lib/contracts";
import { Brand } from "./brand";
import { WORKSPACE_NAV } from "./navigation";

/**
 * Three shapes, all in CSS so there is no toggle state to get out of sync:
 * a 252px rail with labels on desktop, a 78px icon rail on tablets, and a
 * fixed bottom tab bar on phones.
 */
export function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const [needsReplyCount, setNeedsReplyCount] = useState(0);

  useEffect(() => {
    let active = true;
    const loadCount = async () => {
      try {
        const threads = await api<MessageThread[]>("/messages/threads?needs_reply=true");
        if (active) setNeedsReplyCount(threads.length);
      } catch {
        // Navigation stays usable if an integration or the messages API is unavailable.
      }
    };
    void loadCount();
    const timer = window.setInterval(() => void loadCount(), 30_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  return (
    <aside
      aria-label="Основная навигация"
      // z-40 only while the bar is fixed on phones. On desktop the aside is a grid
      // item, and a grid item with a z-index makes its own stacking context even
      // when static — which would paint it over the header's overlays.
      className="fixed inset-x-0 bottom-0 z-40 flex h-[60px] items-center border-t border-line bg-panel px-3
                 shadow-[0_-4px_20px_rgba(0,0,0,.08)]
                 md:static md:z-auto md:h-full md:flex-col md:items-stretch md:gap-2 md:border-r md:border-t-0 md:px-2
                 md:py-4 md:shadow-none lg:px-3.5"
    >
      <Brand className="hidden md:flex md:justify-center md:pb-3 lg:justify-start" />

      <nav className="grid w-full grid-cols-4 gap-1.5 md:flex md:flex-col">
        {WORKSPACE_NAV.map((route) => {
          const active = pathname.startsWith(route.href);
          return (
            <Link
              key={route.href}
              href={route.href}
              aria-current={active ? "page" : undefined}
              className={`relative flex flex-col items-center justify-center gap-[3px] rounded-[10px] border
                          px-1 py-1 text-[9.5px] font-semibold transition-colors
                          md:h-11 md:flex-row md:gap-0 md:rounded-xl md:px-0 md:text-[13px]
                          lg:justify-start lg:gap-3 lg:px-3
                          ${
                            active
                              ? "border-selected-border bg-selected text-heading"
                              : "border-transparent text-muted hover:bg-selected hover:text-fg"
                          }`}
            >
              {active && (
                <span
                  aria-hidden="true"
                  className="absolute inset-x-[22%] -top-[7px] h-[3px] rounded-b bg-[var(--selected-bar)]
                             md:inset-x-auto md:-left-px md:bottom-2 md:top-2 md:h-auto md:w-[3px]
                             md:rounded-l-none md:rounded-r"
                />
              )}
              <route.icon size={18} className="shrink-0" />
              <span className="md:hidden lg:inline">{route.label}</span>
              {route.href === "/messages" && needsReplyCount > 0 && (
                <span
                  aria-label={`Нужен ответ: ${needsReplyCount}`}
                  className="absolute right-1 top-0.5 min-w-4 rounded-full bg-danger px-1 text-center text-[9px] leading-4 text-white md:right-1 md:top-1 lg:static lg:ml-auto"
                >
                  {needsReplyCount > 99 ? "99+" : needsReplyCount}
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      <div className="hidden md:mt-auto md:flex md:w-full md:flex-col md:border-t md:border-line md:pt-2">
        <button
          type="button"
          onClick={() => logout(router)}
          className="flex h-11 items-center justify-center gap-3 rounded-xl border border-transparent px-0 text-[13px] font-semibold text-muted transition-colors hover:bg-danger-soft hover:text-danger lg:justify-start lg:px-3"
          title="Выйти из кабинета"
          aria-label="Выйти из кабинета"
        >
          <LogOut size={18} className="shrink-0" />
          <span className="md:hidden lg:inline">Выйти</span>
        </button>
      </div>
    </aside>
  );
}
