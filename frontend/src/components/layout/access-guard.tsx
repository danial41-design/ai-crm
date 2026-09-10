"use client";

import { usePathname } from "next/navigation";
import { Skeleton } from "@/components/ui/controls";
import { NoAccess } from "@/features/access/access-screen";
import { routeFor } from "./navigation";
import { useSession } from "./session";

/* ==========================================================================
   Route guard.

   Wraps the whole dashboard, so typing a URL is checked the same way clicking
   a rail entry is. It is not the security boundary — every endpoint behind
   every section checks its own permission server-side, and a member who forces
   their way to `/finance` sees a page whose requests all return 403. The guard
   exists so they get an explanation instead of a broken screen.
   ========================================================================== */

export function AccessGuard({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { menu } = useSession();
  const route = routeFor(pathname);

  // `null` means `/auth/me` has not answered yet. Rendering the children would
  // flash a section the member may not have, and rendering the 403 would flash
  // a refusal they do not deserve, so neither is shown.
  if (menu === null) {
    return (
      <div className="flex flex-col gap-3" aria-busy="true">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full rounded-[16px]" />
      </div>
    );
  }

  // A path outside the rail — `/onboarding`, say — is not a guarded section.
  if (!route || route.action === "ai") return <>{children}</>;
  if (menu.includes(route.key)) return <>{children}</>;
  return <NoAccess section={route.label} />;
}
