"use client";

import { usePathname } from "next/navigation";
import { AICommand } from "@/components/command";
import { routeFor } from "./navigation";
import { ThemeToggle } from "./theme-toggle";

export function WorkspaceHeader() {
  const route = routeFor(usePathname());

  return (
    <header
      // Above the mobile tab bar (z-40): the palette and AI sidebar render inside
      // this header, so anything it cannot out-rank would clip them.
      className="sticky top-0 z-50 flex h-16 shrink-0 items-center gap-3 border-b border-line
                 bg-panel px-4 md:px-6"
    >
      <div className="min-w-0 flex-1">
        <h1 className="truncate text-[18px] font-bold tracking-tight text-heading">
          {route?.label ?? "Рабочая зона"}
        </h1>
        <p className="hidden truncate text-[11px] text-muted sm:block">{route?.description}</p>
      </div>
      <div className="flex items-center gap-2">
        <ThemeToggle />
        <AICommand />
      </div>
    </header>
  );
}
