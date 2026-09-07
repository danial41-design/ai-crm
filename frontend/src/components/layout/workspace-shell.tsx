"use client";

import { Menu as MenuIcon } from "lucide-react";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { AICommand } from "@/components/command";
import { Drawer } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { MessageThread } from "@/lib/contracts";
import { NavRail } from "./nav-rail";
import { ProfileMenu } from "./profile-menu";
import { SessionProvider } from "./session";
import { routeFor } from "./navigation";
import { ThemeToggle } from "./theme-toggle";

/* --- Toolbar search -------------------------------------------------------
   The query lives in the shell rather than in the page so the input can sit in
   the toolbar, where the design puts it, while the list that filters on it sits
   two levels down. Pages read it with `useWorkspaceSearch`. */

type SearchValue = {
  query: string;
  setQuery: (next: string) => void;
  /** Pages reach the assistant through this — CSV import and funnel setup both
   *  live inside it, so a page action can hand the operator straight there. */
  openAI: () => void;
};
const SearchContext = createContext<SearchValue>({ query: "", setQuery: () => {}, openAI: () => {} });
export function useWorkspaceSearch(): SearchValue {
  return useContext(SearchContext);
}

/** Routes whose content is searchable from the toolbar. */
const SEARCHABLE = ["/clients", "/leads"];

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const route = routeFor(pathname);
  const [drawer, setDrawer] = useState(false);
  const [ai, setAI] = useState(false);
  // The query is stored with the route it was typed on: reading it back gives ""
  // anywhere else, so a search on one screen never silently filters another and
  // no effect has to reset it.
  const [typed, setTyped] = useState({ path: pathname, value: "" });
  const [needsReply, setNeedsReply] = useState(0);

  const searchable = SEARCHABLE.some((href) => pathname.startsWith(href));
  const query = typed.path === pathname ? typed.value : "";
  const setQuery = useCallback((value: string) => setTyped({ path: pathname, value }), [pathname]);
  const openAI = useCallback(() => setAI(true), []);
  const closeDrawer = useCallback(() => setDrawer(false), []);
  const search = useMemo<SearchValue>(() => ({ query, setQuery, openAI }), [query, setQuery, openAI]);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const threads = await api<MessageThread[]>("/messages/threads?needs_reply=true");
        if (active) setNeedsReply(threads.length);
      } catch {
        // Navigation stays usable when the messaging integration is down.
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 30_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  return (
    <SessionProvider>
      <SearchContext.Provider value={search}>
        <div className="workspace flex h-dvh bg-surface font-sans text-fg md:grid md:grid-cols-[76px_minmax(0,1fr)] lg:grid-cols-[264px_minmax(0,1fr)]">
          {/* Desktop rail. Two widths, one implementation. */}
          <aside className="ap-safe-t hidden shrink-0 flex-col border-r border-line bg-panel md:flex">
            <div className="contents lg:hidden">
              <NavRail compact pathname={pathname} needsReply={needsReply} onOpenAI={openAI} />
            </div>
            <div className="hidden lg:contents">
              <NavRail pathname={pathname} needsReply={needsReply} onOpenAI={openAI} />
            </div>
          </aside>

          {drawer && (
            <Drawer label="Навигация" onClose={closeDrawer}>
              <NavRail pathname={pathname} needsReply={needsReply} onOpenAI={openAI} onNavigate={closeDrawer} />
            </Drawer>
          )}

          <div className="flex min-h-0 min-w-0 flex-col">
            <WorkspaceHeader
              title={route?.label ?? "Рабочая зона"}
              description={route?.description}
              searchable={searchable}
              query={query}
              onQuery={setQuery}
              onBurger={() => setDrawer(true)}
              aiOpen={ai}
              onAIOpen={setAI}
            />
            <main className="min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain">
              <div className={`ap-safe-b mx-auto w-full p-4 md:p-6 ${pathname === "/lessons" ? "max-w-none" : "max-w-[1440px]"}`}>{children}</div>
            </main>
          </div>
        </div>
      </SearchContext.Provider>
    </SessionProvider>
  );
}

function WorkspaceHeader({
  title,
  description,
  searchable,
  query,
  onQuery,
  onBurger,
  aiOpen,
  onAIOpen,
}: {
  title: string;
  description?: string;
  searchable: boolean;
  query: string;
  onQuery: (next: string) => void;
  onBurger: () => void;
  aiOpen: boolean;
  onAIOpen: (open: boolean) => void;
}) {
  // "/" is the search shortcut. Cmd/Ctrl+K already belongs to the AI palette,
  // and taking it back would break a shortcut operators already use.
  useEffect(() => {
    if (!searchable) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
      if (target?.isContentEditable) return;
      event.preventDefault();
      document.getElementById("workspace-search")?.focus();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [searchable]);

  return (
    <header className="ap-blur ap-safe-t sticky top-0 z-[50] flex h-[60px] shrink-0 items-center gap-2 border-b border-line px-3 md:h-[64px] md:gap-3 md:px-6">
      <button
        type="button"
        onClick={onBurger}
        aria-label="Открыть навигацию"
        className="-ml-1 grid h-9 w-9 shrink-0 place-items-center rounded-[10px] text-fg transition-colors hover:bg-selected md:hidden"
      >
        <MenuIcon size={20} strokeWidth={1.9} />
      </button>

      <div className="min-w-0 flex-1">
        <h1 className="truncate text-[17px] font-semibold tracking-[-.02em] text-heading md:text-[19px]">
          {title}
        </h1>
        {description && (
          <p className="hidden truncate text-[12px] leading-tight text-muted sm:block">{description}</p>
        )}
      </div>

      {searchable && (
        <label className="relative hidden min-w-0 items-center sm:flex">
          <svg
            viewBox="0 0 20 20"
            aria-hidden="true"
            className="pointer-events-none absolute left-2.5 h-[15px] w-[15px] text-faint"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
          >
            <circle cx="9" cy="9" r="5.4" />
            <path d="m13.2 13.2 3.3 3.3" />
          </svg>
          <span className="sr-only">Поиск клиента</span>
          <input
            id="workspace-search"
            type="search"
            value={query}
            onChange={(event) => onQuery(event.target.value)}
            onKeyDown={(event) => event.key === "Escape" && onQuery("")}
            placeholder="Поиск клиента…"
            className="h-[34px] w-[190px] rounded-[10px] border border-line bg-panel-subtle pl-[30px] pr-8 text-[13px]
                       text-fg outline-none transition-[width,background-color] duration-200 ease-spring
                       placeholder:text-faint focus:w-[260px] focus:bg-panel lg:w-[240px] lg:focus:w-[320px]"
          />
          {!query && (
            <kbd className="pointer-events-none absolute right-2.5 hidden rounded-[5px] border border-line px-1 font-sans text-[10.5px] leading-[15px] text-faint lg:block">
              /
            </kbd>
          )}
        </label>
      )}

      <div className="flex shrink-0 items-center gap-2">
        <ThemeToggle />
        <AICommand panelOpen={aiOpen} onPanelOpenChange={onAIOpen} />
        <ProfileMenu />
      </div>
    </header>
  );
}
